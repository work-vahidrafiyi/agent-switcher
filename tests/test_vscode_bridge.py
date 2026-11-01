import json
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is needed to exercise the VS Code bridge")
def test_bridge_refreshes_extension_host_once_per_switch(tmp_path):
    extension = Path(__file__).resolve().parents[1] / "src" / "agent_switcher" / "vscode_bridge" / "extension.js"
    script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const home = process.argv[1];
const extensionPath = process.argv[2];
process.env.CODEX_HOME = home;
let restarts = 0;
const state = new Map();
const vscode = {
  workspace: { getConfiguration: () => ({ get: () => '' }) },
  extensions: { getExtension: () => ({ isActive: true }) },
  commands: { executeCommand: async name => {
    assert.equal(name, 'workbench.action.restartExtensionHost');
    restarts++;
  } },
  window: { onDidChangeWindowState: () => ({ dispose() {} }) },
};
const originalLoad = Module._load;
Module._load = function (request, parent, isMain) {
  if (request === 'vscode') return vscode;
  return originalLoad.call(this, request, parent, isMain);
};
const bridge = require(extensionPath);
Module._load = originalLoad;
const context = {
  subscriptions: [],
  workspaceState: {
    get: key => state.get(key),
    update: async (key, value) => { state.set(key, value); },
  },
};
(async () => {
  await bridge.activate(context);
  const dir = path.join(home, '.agent-switcher');
  const signal = path.join(dir, 'switch.json');
  const temporary = path.join(dir, '.switch.tmp');
  fs.writeFileSync(temporary, JSON.stringify({ generation: 'a'.repeat(32), profile: 'work' }));
  fs.renameSync(temporary, signal);
  await new Promise(resolve => setTimeout(resolve, 1000));
  assert.equal(restarts, 1);
  const id = state.get('clientId');
  const ack = JSON.parse(fs.readFileSync(path.join(dir, 'vscode', `${id}.json`), 'utf8'));
  assert.deepEqual(ack, { generation: 'a'.repeat(32), status: 'restarting' });
  bridge.deactivate();
  await bridge.activate(context);
  await new Promise(resolve => setTimeout(resolve, 800));
  assert.equal(restarts, 1);
  const applied = JSON.parse(fs.readFileSync(path.join(dir, 'vscode', `${id}.json`), 'utf8'));
  assert.deepEqual(applied, { generation: 'a'.repeat(32), status: 'applied' });
  bridge.deactivate();
})().catch(error => { console.error(error); process.exitCode = 1; bridge.deactivate(); });
"""
    subprocess.run(["node", "-e", script, str(tmp_path), str(extension)], check=True, timeout=10)
