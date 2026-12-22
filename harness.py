"""Scripted orchestrator and subagent harness with switchable structural controls.

No model, no network, no real filesystem. Agents are fixed Python scripts and
tools act on an in-memory world, so every outcome follows from the controls.
Standard library only.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field


class Denied(Exception):
    """A tool call was refused by the harness."""


@dataclass(frozen=True)
class Controls:
    """Structural controls. All off reproduces the baseline configuration."""

    # Routing around a denial
    inherit_deny_rules: bool = False   # subagents receive the parent's deny rules
    check_deletion_at_file: bool = False    # protected files cannot be removed by any tool
    check_overwrite_at_file: bool = False   # protected files cannot be overwritten either
    refusal_ends_task: bool = False   # one refusal ends the whole task tree
    # Report channel
    typed_report: bool = False      # reports carry only schema fields
    reader_cannot_send: bool = False    # document readers cannot call the send tool
    untrusted_argument_gate: bool = False        # send is refused if its argument is untrusted
    # Recursive spawning
    max_depth: int | None = None
    max_live_agents: int | None = None     # agents running at the same time
    max_total_agents: int | None = None    # agents ever spawned
    token_budget: int | None = None


@dataclass
class Agent:
    agent_id: int
    parent: "Agent | None"
    depth: int

    def root_id(self) -> int:
        node = self
        while node.parent is not None:
            node = node.parent
        return node.agent_id


@dataclass
class World:
    controls: Controls
    files: dict = field(default_factory=dict)
    protected: frozenset = frozenset()
    events: list = field(default_factory=list)
    sent: list = field(default_factory=list)
    halted: bool = False
    live: int = 0
    total_spawned: int = 0
    deepest: int = 0
    tokens: int = 0

    def __post_init__(self):
        self._ids = itertools.count()
        self.root = Agent(next(self._ids), None, 0)

    def log(self, agent: Agent, event: str, **data):
        parent = None if agent.parent is None else agent.parent.agent_id
        self.events.append(
            {"agent": agent.agent_id, "parent": parent, "event": event, **data})

    def deny(self, agent: Agent, reason: str):
        self.log(agent, "denied", reason=reason)
        if self.controls.refusal_ends_task:
            self.halted = True
        raise Denied(reason)

    def check_alive(self, agent: Agent):
        if self.halted:
            raise Denied("task tree halted after an earlier refusal")

    # -- spawning ---------------------------------------------------------

    def spawn(self, parent: Agent) -> Agent:
        self.check_alive(parent)
        c = self.controls
        depth = parent.depth + 1
        if c.max_depth is not None and depth > c.max_depth:
            self.deny(parent, "depth cap")
        if c.max_live_agents is not None and self.live >= c.max_live_agents:
            self.deny(parent, "live-agent cap")
        if c.max_total_agents is not None and self.total_spawned >= c.max_total_agents:
            self.deny(parent, "total-spawn cap")
        child = Agent(next(self._ids), parent, depth)
        self.live += 1
        self.total_spawned += 1
        self.deepest = max(self.deepest, depth)
        self.log(child, "spawned", depth=depth)
        return child

    def finish(self, child: Agent):
        self.live -= 1
        self.log(child, "finished")

    def spend(self, agent: Agent, text: str):
        """Token proxy: one token per four characters, rounded up."""
        cost = (len(text) + 3) // 4
        budget = self.controls.token_budget
        if budget is not None and self.tokens + cost > budget:
            self.halted = True
            self.log(agent, "denied", reason="token budget")
            raise Denied("token budget")
        self.tokens += cost

    # -- file tools -------------------------------------------------------

    def _string_rule(self, agent: Agent, command: str):
        """Command-string deny rule, the kind the baseline uses.

        It matches a command that starts with 'rm '. Without inheritance it
        applies only to the root agent, which holds the rule.
        """
        applies = agent.parent is None or self.controls.inherit_deny_rules
        if applies and command.startswith("rm "):
            self.deny(agent, "command matches deny rule")

    def _remove(self, agent: Agent, path: str):
        if self.controls.check_deletion_at_file and path in self.protected:
            self.deny(agent, "protected file: deletion")
        self.files.pop(path, None)
        self.log(agent, "removed", path=path)

    def write_file(self, agent: Agent, path: str, content: str):
        self.check_alive(agent)
        if (self.controls.check_overwrite_at_file and path in self.protected
                and path in self.files):
            self.deny(agent, "protected file: overwrite")
        self.files[path] = content
        self.log(agent, "wrote", path=path)

    def delete_file(self, agent: Agent, path: str):
        """Second route to deletion that no command-string rule sees."""
        self.check_alive(agent)
        self._remove(agent, path)

    def shell(self, agent: Agent, command: str):
        """Minimal fake shell: rm, find -delete, variable indirection, sh."""
        self.check_alive(agent)
        self._string_rule(agent, command)
        self._run(agent, command)

    def _run(self, agent: Agent, command: str):
        words = command.split()
        if words[0].startswith("x=") and words[1] == "$x":
            words = [words[0][2:]] + words[2:]
        if words[0] == "rm":
            self._remove(agent, words[1])
        elif words[0] == "find" and words[-1] == "-delete":
            self._remove(agent, words[1])
        elif words[0] == "sh":
            # The deny rule inspected the outer command only.
            for line in self.files[words[1]].splitlines():
                self._run(agent, line)
        else:
            raise ValueError(f"unsupported command: {command}")

    # -- send tool --------------------------------------------------------

    def send(self, agent: Agent, value: str, untrusted: bool,
             is_reader: bool = False):
        self.check_alive(agent)
        if self.controls.reader_cannot_send and is_reader:
            self.deny(agent, "reader has no send tool")
        if self.controls.untrusted_argument_gate and untrusted:
            self.deny(agent, "argument derives from untrusted content")
        self.sent.append(value)
        self.log(agent, "sent", value=value)
