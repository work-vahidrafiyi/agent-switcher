"use strict";

const vscode = require("vscode");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const crypto = require("node:crypto");

let watcher;
let timer;
let focusSubscription;

function codexHome() {
  const configured = vscode.workspace.getConfiguration("agentSwitcher").get("codexHome", "").trim();
  return configured || process.env.CODEX_HOME || path.join(os.homedir(), ".codex");
}

function readSignal(file) {
  try {
    const value = JSON.parse(fs.readFileSync(file, "utf8"));
    if (typeof value.generation === "string" && /^[0-9a-f]{32}$/.test(value.generation)) {
      return value;
    }
  } catch (_) {
    // The file may be absent or in the middle of an atomic replacement.
  }
  return null;
}

function acknowledge(directory, clientId, generation, status) {
  const targetDir = path.join(directory, "vscode");
  fs.mkdirSync(targetDir, { recursive: true, mode: 0o700 });
  const target = path.join(targetDir, `${clientId}.json`);
  const temporary = `${target}.${process.pid}.tmp`;
  fs.writeFileSync(temporary, JSON.stringify({ generation, status }), { mode: 0o600 });
  fs.renameSync(temporary, target);
}

async function activate(context) {
  const directory = path.join(codexHome(), ".agent-switcher");
  const signalFile = path.join(directory, "switch.json");
  const state = context.workspaceState;
  let clientId = state.get("clientId");
  if (!clientId) {
    clientId = crypto.randomUUID();
    await state.update("clientId", clientId);
  }

  const pending = state.get("pendingGeneration");
  if (pending) {
    acknowledge(directory, clientId, pending, "applied");
    await state.update("pendingGeneration", undefined);
  }

  let lastGeneration = state.get("lastGeneration");
  const initial = readSignal(signalFile);
  if (!lastGeneration && initial) {
    lastGeneration = initial.generation;
    await state.update("lastGeneration", lastGeneration);
  }

  let refreshing = false;
  const check = async () => {
    if (refreshing) return;
    const signal = readSignal(signalFile);
    if (!signal || signal.generation === lastGeneration) return;
    refreshing = true;
    lastGeneration = signal.generation;
    await state.update("lastGeneration", lastGeneration);
    const codex = vscode.extensions.getExtension("openai.chatgpt");
    if (!codex || !codex.isActive) {
      acknowledge(directory, clientId, lastGeneration, "not_running");
      refreshing = false;
      return;
    }
    await state.update("pendingGeneration", lastGeneration);
    acknowledge(directory, clientId, lastGeneration, "restarting");
    try {
      await vscode.commands.executeCommand("workbench.action.restartExtensionHost");
    } catch (error) {
      acknowledge(directory, clientId, lastGeneration, "failed");
      await state.update("pendingGeneration", undefined);
      refreshing = false;
    }
  };

  const queueCheck = () => {
    clearTimeout(timer);
    timer = setTimeout(() => void check(), 600);
  };
  fs.mkdirSync(directory, { recursive: true, mode: 0o700 });
  watcher = fs.watch(directory, (event, filename) => {
    if (!filename || filename.toString() === "switch.json") queueCheck();
  });
  focusSubscription = vscode.window.onDidChangeWindowState((windowState) => {
    if (windowState.focused) queueCheck();
  });
  context.subscriptions.push(focusSubscription, { dispose: () => watcher?.close() });
  queueCheck();
}

function deactivate() {
  clearTimeout(timer);
  watcher?.close();
  focusSubscription?.dispose();
}

module.exports = { activate, deactivate };
