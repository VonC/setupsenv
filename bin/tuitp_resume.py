"""Tell the agent panes that tuitp starts to resume the llm-shared session paused in their checkout.

An llm-shared pause leaves one resume prompt per checkout, in its review
artifact home: `a.session-resume.local.md`, whose first line names the agent
that paused (`# chatgpt: Resume session: <task>`). Once resume-session has
read that prompt, the receipt `a.session-resume.used.local.md` holds its
SHA-256. A prompt with no receipt for its bytes waits for its agent.

When tuitp starts the panes of a session, the first pane declared for that
agent and folder runs resume-session, and the other agent pane of the same
session runs review-resume as reviewer: whatever the pause was, a session with
two agents resumes one and gets the other back to reviewing. Before, the other
agent got review-resume only after a review requestor's pause. tuitp only
reads these files: resume-session and review-resume make every check again
before they act.

Every session that tuitp starts with an agent pane gets a resume-session, also
without a prompt waiting: resume-session then resumes from the checkout's
latest notes, or says that nothing can be resumed and does nothing. It goes to
the agent that last worked in the checkout, as resume-session finds it: the
latest entry for the checkout in llm-shared's session journal, else the
`Resumed by` of its receipt. When neither names an agent with a pane for the
folder, the first agent pane declared for it takes it. Before, a session whose
prompt had been read already started with no resume at all, and its agent
began a new conversation without a word.

Codex starts with its command as its prompt argument, so that the start its
pane makes again after a failed startup still runs it. Run as a script, this
module is the helper that types each Claude command into its pane once Claude
is at its prompt, through `tuios ask-agent`.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import configparser
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from tuitp_model import PANE_ROLES, key, pane_name

PROMPT, RECEIPT = "a.session-resume.local.md", "a.session-resume.used.local.md"
# The agent ids that llm-shared's pause-session writes, by pane role.
AGENTS = {"Claude": "claude", "Codex": "chatgpt"}
# How each agent calls an llm-shared skill. "as reviewer" is the role that
# review-resume takes only from the person: tuitp asks it on their behalf.
COMMANDS = {("Claude", "resume"): "/resume-session",
            ("Codex", "resume"): "$llm-shared:resume-session",
            ("Claude", "review"): "/review-resume as reviewer",
            ("Codex", "review"): "$llm-shared:review-resume as reviewer"}
# The agents whose pane starts them with their command, instead of the helper typing it.
STARTS_WITH = {"Codex"}
HEADING = re.compile(r"# ([a-z0-9-]+): Resume session: (.*)")
# An entry of llm-shared's session journal: "## Pause by claude at <time> in `<checkout>`".
JOURNAL_ENTRY = re.compile(r"^## (?:Pause|Resume) by ([a-z0-9-]+) at (\S+) in `(.+)`\s*$", re.MULTILINE)
# Long enough for a Claude that fails its first start twice, or for the person
# to answer a "Trust this folder?" question.
WAIT_MS = 600_000
# Once at its prompt, a Claude just started gets this long before its command
# is typed: every agent of the run starts at once, and the load drops after.
SETTLE_S = 15
# A Claude shows it took a command through its prompt hook, which starts
# tuios.exe: with every agent starting, that came 5 to 18 s after Enter on
# 2026-10-28, past the 5 s that tuios queue allows, which then warned for
# nothing.
STALL_MS = 60_000
# Past this, ask-agent stops waiting for the turn to end, a command taken
# counting as delivered: its 30 s wait for the agent to rest, then STALL_MS.
ASK_MS = 100_000


def artifact_home(root: Path) -> Path:
    """Return the review artifact home of a checkout: `.reviews`, unless `.review-artifacts.ini` declares another."""
    declaration = root / ".review-artifacts.ini"
    if not declaration.exists():
        return root / ".reviews"
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    try:
        parser.read_string(declaration.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, configparser.Error) as error:
        raise ValueError(f"cannot read {declaration}: {error}") from error
    if parser.sections() != ["review-artifacts"] or set(parser["review-artifacts"]) != {"home"}:
        raise ValueError(f"{declaration} must declare only [review-artifacts] home")
    relative = Path(parser["review-artifacts"]["home"].strip())
    home = (root / relative).resolve()
    if relative.is_absolute() or root.resolve() not in home.parents:
        raise ValueError(f"{declaration} must name a folder inside the checkout")
    return home


def field(text, name):
    match = re.search(rf"^- {re.escape(name)}: *(.*?) *$", text, re.MULTILINE)
    return match[1] if match else None


def same_place(path) -> str:
    """Return a path in the form that compares two checkouts as the file system does."""
    return os.path.normcase(os.path.realpath(path))


def journal_path() -> Path:
    """Return llm-shared's session journal: under USERPROFILE, or HOME only where USERPROFILE is unset."""
    base = os.environ.get("USERPROFILE") or os.environ.get("HOME") or str(Path.home())
    return Path(base) / ".llm-shared" / "sessions.journal.md"


def journal_agents(path: Path) -> dict:
    """Return, per checkout, the agent of its latest pause or resume entry in the session journal."""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return {}
    latest = {}
    for agent, stamp, checkout in JOURNAL_ENTRY.findall(text):
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            continue  # An entry whose time cannot be read tells nothing about order.
        place = same_place(checkout)
        if place not in latest or when >= latest[place][0]:
            latest[place] = (when, agent)
    return {place: agent for place, (_, agent) in latest.items()}


def last_agent(root: Path, journal: dict):
    """Return the agent that last worked in the checkout, as resume-session finds it, or None.

    The latest session journal entry for the checkout names it; without one,
    the `Resumed by` field of the checkout's receipt does.
    """
    agent = journal.get(same_place(root))
    if agent:
        return agent
    try:
        flag = (artifact_home(root) / RECEIPT).read_text(encoding="utf-8-sig", errors="replace")
    except (OSError, ValueError):
        return None
    resumed = field(flag, "Resumed by") or ""
    return resumed if re.fullmatch(r"[a-z0-9-]+", resumed) else None


def waiting_prompt(root: Path):
    """Return the author, title and role of the checkout's resume prompt that no resume-session read, or None.

    Raises ValueError where resume-session would stop instead: an empty prompt,
    or a receipt that it cannot match to this prompt and checkout.
    """
    home = artifact_home(root)
    prompt = home / PROMPT
    if not prompt.is_file():
        return None
    data = prompt.read_bytes()
    text = "\n".join(data.decode("utf-8-sig", errors="replace").splitlines())  # CRLF or LF alike.
    if not text.strip():
        raise ValueError(f"{prompt} is empty")
    first = text.splitlines()[0].strip()
    heading = HEADING.fullmatch(first)
    # A prompt saved before agents named themselves has no author: no agent takes it.
    found = {"author": heading[1] if heading else "unknown", "title": heading[2] if heading else first.lstrip("# "),
             "role": field(text, "Session role") or ""}
    receipt = home / RECEIPT
    if not receipt.is_file():
        return found
    flag = receipt.read_text(encoding="utf-8-sig", errors="replace")
    digest, used_root = field(flag, "SHA-256") or "", field(flag, "Project root") or ""
    if field(flag, "Prompt") != PROMPT or not re.fullmatch(r"[0-9a-fA-F]{64}", digest) or not used_root:
        raise ValueError(f"{receipt} is not a resume-session receipt")
    if os.path.normcase(os.path.realpath(used_root)) != os.path.normcase(os.path.realpath(root)):
        raise ValueError(f"{receipt} names another checkout: {used_root}")
    return None if digest.lower() == hashlib.sha256(data).hexdigest() else found


def resume_plan(layout, starting, journal=None):
    """Return the commands for the agent panes of the starting sessions, and the lines that describe them.

    A checkout's waiting prompt goes to the first pane that the whole list
    declares for the agent that paused it. Every other checkout still gets
    resume-session, in the first pane of the agent that last worked there
    (last_agent), else of the first agent the list declares for its folder:
    resume-session resumes from the latest notes, or says that there is
    nothing to resume. In the session that holds that pane, the other agent
    pane runs review-resume as reviewer, whatever the pause was. Only the panes
    of the starting sessions get a command: an agent that already runs is not
    interrupted. A command marked "start" is the prompt its agent starts with;
    the helper types the others. journal maps each checkout to the agent of
    its latest session journal entry; None reads llm-shared's journal.
    """
    first = {}  # (folder key, agent id) -> (session name, pane role) declared first
    declared = {}  # Folder key -> its agent ids, in the order the list declares their panes.
    for session in layout.sessions.values():
        for role in PANE_ROLES[session.kind]:
            if role in AGENTS:
                place = key(session.folder)
                if (place, AGENTS[role]) not in first:
                    first[place, AGENTS[role]] = (session.name, role)
                    declared.setdefault(place, []).append(AGENTS[role])
    if journal is None:
        journal = journal_agents(journal_path())
    deliveries, lines, prompts = [], [], {}
    for session in starting:
        # The agents of a pane take its folder, where tuitp starts them, as their checkout.
        root, place = Path(session.folder), key(session.folder)
        if place not in declared:
            continue  # No agent pane anywhere for this folder: nothing can run resume-session.
        if place not in prompts:
            try:
                prompts[place] = waiting_prompt(root)
            except (OSError, ValueError) as error:
                prompts[place] = error
        prompt = prompts[place]
        waiting = prompt if isinstance(prompt, dict) else None
        author = waiting["author"] if waiting else None
        if author and (place, author) in first:
            owner, about = author, f"for the prompt {author} paused for {waiting['title']!r}"
        else:
            last = last_agent(root, journal)
            owner = last if (place, last) in first else declared[place][0]
            if isinstance(prompt, Exception):
                why = f"its resume prompt cannot be read ({prompt}): resume-session reports it and stops"
            elif waiting:
                agent = next((role for role, agent in AGENTS.items() if agent == author), author)
                why = (f"the prompt {author} paused for {waiting['title']!r} names no agent"
                       if author == "unknown" else f"the list declares no {agent} pane for {root}"
                       ) + ": resume-session asks whether to resume it here"
            else:
                why = "no resume prompt waits: it resumes from the latest notes, or says there is nothing to resume"
            who = (f"{owner} worked here last" if owner == last
                   else "no agent with a pane here is recorded as the last one to work here")
            about = f"since {why}; {who}"
        commands = []
        resumes_here = first[place, owner][0] == session.name
        for role in PANE_ROLES[session.kind]:
            me = AGENTS.get(role)
            if not me or first[place, me] != (session.name, role):
                continue  # A CMD pane, or another pane holds this agent's part for the checkout.
            if me == owner:
                action = "resume"
            elif resumes_here:
                action = "review"  # The other agent of the session that resumes goes back to reviewing.
            else:
                continue
            text, start = COMMANDS[role, action], role in STARTS_WITH
            deliveries.append({"session": session.name, "window": pane_name(role, session.id), "text": text,
                               **({"start": True} if start else {})})
            commands.append(f"{role} {'starts with' if start else 'runs'} {text}")
        if commands:
            lines.append(f"RESUME session {session.name}: {' and '.join(commands)}, {about}")
        elif first[place, owner][0] not in {other.name for other in starting}:
            holder, role = first[place, owner]
            lines.append(f"NOTE session {session.name}: no resume here: {role} of session {holder}, which runs "
                         "already, holds this checkout's resume-session: run it there if it is needed")
    return deliveries, lines


def deliver(tuios, deliveries, log, run=subprocess.run, wait_ms=WAIT_MS, settle_s=SETTLE_S, sleep=time.sleep):
    """Type each command in its pane once the agent there is at rest and settled, all panes at once."""
    def call(*argv):
        return run([tuios, *argv], capture_output=True, text=True, encoding="utf-8", errors="replace",
                   creationflags=subprocess.CREATE_NO_WINDOW)

    def one(item):
        pane, text = f"{item['session']}/{item['window']}", item["text"]
        target = ["-s", item["session"], "-w", item["window"]]
        # Before the agent runs, the pane is a CMD that activates senv: type
        # only once its agent reports, so that nothing lands in that CMD.
        waited = call("wait-for", "agent-state", *target, "--until", "idle,done", "--timeout", str(wait_ms))
        if waited.returncode:
            log(f"{pane}: no agent at its prompt, {text} not typed: {(waited.stderr or waited.stdout).strip()}")
            return
        sleep(settle_s)
        # ask-agent types it once the agent is not mid-turn, never over a
        # question it waits on, then waits STALL_MS for the agent to take it.
        asked = call("ask-agent", *target, "--stall-timeout", str(STALL_MS), "--timeout", str(ASK_MS),
                     "--lines", "1", "--json", "--", text)
        try:
            answer = json.loads(asked.stdout)
        except ValueError:
            answer = {}
        if not asked.returncode and answer.get("success"):
            log(f"{pane}: {text} taken, the agent is {answer.get('state')}")
            return
        error = (answer.get("error") or asked.stderr or asked.stdout).strip()
        log(f"{pane}: {text} not taken: {error.splitlines()[0] if error else f'exit {asked.returncode}'}")
        # As tuios queue would, put a question in the Inbox, unless the agent
        # works or already waits on a question of its own.
        marked = call("set-agent-state", "needs_input", *target, "--kind", "question", "--if-state", "idle,done",
                      "-m", f"tuitp could not have {text} taken here: look at the pane")
        if marked.returncode:
            log(f"{pane}: no Inbox question: {(marked.stderr or marked.stdout).strip()}")

    # Each ask stays open while the turn it starts runs: one worker per pane.
    with ThreadPoolExecutor(max_workers=len(deliveries) or 1) as pool:
        list(pool.map(one, deliveries))


def main(argv):
    tuios, deliveries = argv[0], json.loads(argv[1])
    def log(message):
        print(time.strftime("%Y-%m-%d %H:%M:%S ") + message, flush=True)
    deliver(tuios, deliveries, log)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
