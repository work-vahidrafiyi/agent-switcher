# Agent Switcher Bridge

This small VS Code extension listens for local account switches from Agent
Switcher. After a switch it restarts the VS Code extension host so the Codex
extension starts a new app-server and reads the selected account. Editor
windows stay open, but all VS Code extensions restart and active agent turns
are interrupted. Agent Switcher's GUI warns before switching while Codex is
running.

The bridge reads only the switch generation and local profile name. It never
reads or transmits Codex credentials. For a custom Codex home, set
`agentSwitcher.codexHome` in VS Code to the same path used by Agent Switcher.
