#!/usr/bin/env node
'use strict';

// DSH runs this file with its own Electron executable + ELECTRON_RUN_AS_NODE=1.
// It locates a Python 3.8+ interpreter and transparently converts this process
// into the announcement-skill stdio MCP server. stdout is reserved for JSON-RPC:
// all diagnostics go to stderr only.

const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const serverPath = path.join(__dirname, 'mcp_server.py');
const isWindows = process.platform === 'win32';
const candidates = [];
const seen = new Set();

function add(command, args = [], origin = 'PATH') {
  if (!command) return;
  const key = `${command}\u0000${args.join('\u0000')}`;
  if (seen.has(key)) return;
  seen.add(key);
  candidates.push({ command, args, origin });
}

function addPythonFromDirectory(dir, origin) {
  try {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (!entry.isDirectory() || !/^Python3/i.test(entry.name)) continue;
      add(path.join(dir, entry.name, isWindows ? 'python.exe' : 'bin/python3'), [], origin);
    }
  } catch {
    // The directory is optional; a missing candidate is not an error.
  }
}

function collectCandidates() {
  const override = (process.env.ANNOUNCEMENT_SKILL_PYTHON || '').trim().replace(/^"|"$/g, '');
  if (override) add(override, [], 'ANNOUNCEMENT_SKILL_PYTHON');

  // PATH first so a user-managed Python installation wins over fallbacks.
  if (isWindows) {
    add('py', ['-3'], 'PATH');
    add('python3', [], 'PATH');
    add('python', [], 'PATH');
  } else {
    add('python3', [], 'PATH');
    add('python', [], 'PATH');
  }

  if (isWindows) {
    if (process.env.LOCALAPPDATA) addPythonFromDirectory(path.join(process.env.LOCALAPPDATA, 'Programs', 'Python'), 'LOCALAPPDATA');
    for (const base of [process.env.ProgramFiles, process.env['ProgramFiles(x86)']]) {
      if (base) addPythonFromDirectory(base, 'Program Files');
    }
    add('C:\\Program Files\\LibreOffice\\program\\python.exe', [], 'LibreOffice fallback');
  } else {
    add('/opt/homebrew/bin/python3', [], 'Homebrew fallback');
    add('/usr/local/bin/python3', [], 'local fallback');
    add('/usr/bin/python3', [], 'system fallback');
  }
  return candidates;
}

function hasSupportedPython(candidate) {
  try {
    const probe = spawnSync(
      candidate.command,
      [...candidate.args, '-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)'],
      { stdio: 'ignore', windowsHide: true, timeout: 5000 },
    );
    return probe.status === 0;
  } catch {
    return false;
  }
}

function main() {
  if (!fs.existsSync(serverPath)) {
    console.error(`[dsh-announcement-skill] MCP server not found: ${serverPath}`);
    process.exit(1);
  }

  const selected = collectCandidates().find(hasSupportedPython);
  if (!selected) {
    console.error(
      '[dsh-announcement-skill] Python 3.8+ was not found. Install Python, or set ANNOUNCEMENT_SKILL_PYTHON to the python.exe path before starting DSH, then reload the plugin.\n' +
      '未找到 Python 3.8+ 解释器：请安装 Python，或在启动 DSH 前把环境变量 ANNOUNCEMENT_SKILL_PYTHON 设为 python.exe 的绝对路径，然后重新加载插件。'
    );
    process.exit(127);
  }

  const child = spawn(selected.command, [...selected.args, '-u', serverPath, 'stdio'], {
    stdio: ['inherit', 'inherit', 'inherit'],
    windowsHide: true,
    env: { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' },
  });

  let exited = false;
  for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
    try {
      process.on(signal, () => {
        if (!exited && !child.killed) child.kill(signal);
      });
    } catch {
      // Some signals do not exist on Windows; DSH closes stdin on shutdown.
    }
  }

  child.on('error', (error) => {
    console.error(`[dsh-announcement-skill] Could not start Python (${selected.origin}): ${error.message}`);
  });
  child.on('exit', (code, signal) => {
    exited = true;
    process.exit(code ?? (signal ? 0 : 1));
  });
}

main();
