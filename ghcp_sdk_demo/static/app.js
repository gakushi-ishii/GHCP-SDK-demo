// ─── GitHub Copilot SDK Demo - Frontend ───

// ─── 認証管理 ───

let authState = { authenticated: false, mode: 'legacy', user: null };

async function checkAuthStatus() {
  try {
    const res = await fetch('/auth/status');
    authState = await res.json();
  } catch {
    authState = { authenticated: false, mode: 'legacy', user: null };
  }
  updateAuthUI();
}

function updateAuthUI() {
  const authArea = document.getElementById('auth-area');
  const loginScreen = document.getElementById('login-screen');
  const mainContent = document.getElementById('main-content');

  if (authState.mode === 'legacy') {
    // レガシーモード: ログイン不要、すべて表示
    authArea.innerHTML = '<span class="auth-badge">🔧 レガシーモード</span>';
    loginScreen.style.display = 'none';
    mainContent.style.display = '';
  } else if (authState.authenticated) {
    // OAuth モード: 認証済み
    const user = authState.user;
    const copilotBadge = authState.has_copilot
      ? '<span class="copilot-badge copilot-ok">✅ Copilot</span>'
      : '<span class="copilot-badge copilot-ng">⚠️ Copilot 未契約</span>';
    authArea.innerHTML = `
      <div class="user-info">
        <img src="${user.avatar_url}" alt="${user.login}" class="user-avatar">
        <span class="user-login">${user.login}</span>
        ${copilotBadge}
        <button class="logout-btn" onclick="logout()">ログアウト</button>
      </div>
    `;
    loginScreen.style.display = 'none';
    mainContent.style.display = '';

    // Copilot 未契約の場合は警告表示
    if (!authState.has_copilot) {
      const warning = document.createElement('div');
      warning.className = 'copilot-warning';
      warning.textContent = '⚠️ GitHub Copilot のサブスクリプションが検出されませんでした。デモが正常に動作しない場合があります。';
      const mainEl = document.getElementById('main-content');
      if (mainEl && !mainEl.querySelector('.copilot-warning')) {
        mainEl.prepend(warning);
      }
    }
  } else {
    // OAuth モード: 未認証
    authArea.innerHTML = '';
    loginScreen.style.display = '';
    mainContent.style.display = 'none';
  }
}

async function logout() {
  await fetch('/auth/logout', { method: 'POST' });
  window.location.reload();
}

// 初期化時に認証状態を確認
checkAuthStatus();

// ─── タブ切り替え ───

document.querySelectorAll('.tab').forEach(tab => {
  tab.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
    document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
    tab.classList.add('active');
    document.getElementById(`tab-${tab.dataset.tab}`).classList.add('active');
  });
});

// ─── ユーティリティ ───

/**
 * ツール呼び出しの表示判定
 * - MCP ツール → 表示（サーバー名付き）
 * - カスタムツール（knownTools） → 表示
 * - CLI 組み込みツール → 非表示
 * @returns {string|null} 表示テキスト。null なら非表示
 */
function formatToolCall(toolName, mcpServer, mcpTool) {
  if (mcpServer) {
    const displayTool = mcpTool || toolName;
    return `🔧 ツール呼び出し: ${displayTool} (MCP: ${mcpServer})`;
  }
  if (knownTools.has(toolName)) {
    return `🔧 ツール呼び出し: ${toolName}`;
  }
  // CLI 組み込みツール → 非表示
  return null;
}

function addMessage(containerId, role, text) {
  const container = document.getElementById(containerId);
  const div = document.createElement('div');
  div.className = `message ${role}`;
  div.textContent = text;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
  return div;
}

function setFormLoading(formId, loading) {
  const form = document.getElementById(formId);
  const btn = form.querySelector('button');
  const inputs = form.querySelectorAll('input, select');
  btn.disabled = loading;
  inputs.forEach(i => i.disabled = loading);
  btn.textContent = loading ? '生成中...' : '送信';
  if (formId === 'codegen-form') btn.textContent = loading ? '生成中...' : '生成';
}

/**
 * SSE ストリームを読んで処理する共通関数
 */
async function streamRequest(url, body, handlers) {
  try {
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });

    if (res.status === 401) {
      // 認証切れ → ログイン画面へ
      window.location.href = '/auth/login';
      return;
    }

    if (!res.ok) {
      const errText = await res.text();
      handlers.onError?.(errText);
      return;
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';

      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        try {
          const data = JSON.parse(line.slice(6));
          if (data.type === 'delta') {
            handlers.onDelta?.(data.content);
          } else if (data.type === 'done') {
            handlers.onDone?.(data.content);
          } else if (data.type === 'tool_start') {
            handlers.onToolStart?.(data.tool, data.mcp_server, data.mcp_tool);
          } else if (data.type === 'permission_request') {
            handlers.onPermissionRequest?.(data.approval_id, data.kind, data.tool_name, data.tool_args);
          }
        } catch (e) {
          // JSON パースエラーは無視
        }
      }
    }
  } catch (err) {
    handlers.onError?.(err.message);
  }
}

// ─── チャットデモ ───

document.getElementById('chat-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const input = document.getElementById('chat-input');
  const prompt = input.value.trim();
  if (!prompt) return;

  input.value = '';
  addMessage('chat-messages', 'user', prompt);
  setFormLoading('chat-form', true);

  const assistantDiv = addMessage('chat-messages', 'assistant', '');

  await streamRequest('/api/chat', { prompt }, {
    onDelta(content) {
      assistantDiv.textContent += content;
      assistantDiv.parentElement.scrollTop = assistantDiv.parentElement.scrollHeight;
    },
    onDone() {
      // ストリーミング完了
    },
    onError(err) {
      assistantDiv.textContent = `⚠️ エラー: ${err}`;
      assistantDiv.style.color = '#f85149';
    },
  });

  setFormLoading('chat-form', false);
});

// ─── コード生成デモ ───

document.getElementById('codegen-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const input = document.getElementById('codegen-input');
  const lang = document.getElementById('codegen-language');
  const description = input.value.trim();
  if (!description) return;

  const codeEl = document.getElementById('codegen-code');
  codeEl.textContent = '';
  setFormLoading('codegen-form', true);

  await streamRequest('/api/codegen', { description, language: lang.value }, {
    onDelta(content) {
      codeEl.textContent += content;
    },
    onDone() {},
    onError(err) {
      codeEl.textContent = `⚠️ エラー: ${err}`;
    },
  });

  setFormLoading('codegen-form', false);
});

// ─── カスタムツール情報読み込み ───

const knownTools = new Set();

async function loadToolsInfo() {
  try {
    const res = await fetch('/api/tools/info');
    if (!res.ok) return;
    const tools = await res.json();

    // 登録済みツール名を記録
    tools.forEach(t => knownTools.add(t.name));

    // ボタン描画
    const container = document.getElementById('tools-buttons');
    if (container) {
      container.innerHTML = tools.map(tool => `
        <button type="button" class="tool-action-btn" data-prompt="${tool.sample_prompt}" title="${tool.description}">
          <span class="tool-action-icon">${tool.icon}</span>
          <span class="tool-action-label">${tool.name}</span>
        </button>
      `).join('');

      container.querySelectorAll('.tool-action-btn').forEach(btn => {
        btn.addEventListener('click', () => {
          const input = document.getElementById('tools-input');
          input.value = btn.dataset.prompt;
          document.getElementById('tools-form').dispatchEvent(new Event('submit'));
        });
      });
    }

    // ドロップダウン描画
    const selector = document.getElementById('tools-selector');
    if (selector) {
      tools.forEach(tool => {
        const opt = document.createElement('option');
        opt.value = tool.name;
        opt.textContent = `${tool.icon} ${tool.name}`;
        selector.appendChild(opt);
      });

      selector.addEventListener('change', () => {
        if (!selector.value) return;
        const input = document.getElementById('tools-input');
        const mention = `@${selector.value} `;
        // 既存の @mention を除去してから挿入
        const cleaned = input.value.replace(/@\w+\s*/g, '').trim();
        input.value = mention + (cleaned ? cleaned : '');
        input.focus();
        input.selectionStart = input.selectionEnd = input.value.length;
        selector.value = '';
      });
    }
  } catch { /* ignore */ }
}

// 初期化時にツール情報を読み込み
loadToolsInfo();

// ─── カスタムツールデモ ───

document.getElementById('tools-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const input = document.getElementById('tools-input');
  const prompt = input.value.trim();
  if (!prompt) return;

  input.value = '';
  addMessage('tools-messages', 'user', prompt);
  setFormLoading('tools-form', true);

  const assistantDiv = addMessage('tools-messages', 'assistant', '');

  await streamRequest('/api/tools', { prompt }, {
    onDelta(content) {
      assistantDiv.textContent += content;
      assistantDiv.parentElement.scrollTop = assistantDiv.parentElement.scrollHeight;
    },
    onDone() {},
    onToolStart(toolName, mcpServer, mcpTool) {
      const text = formatToolCall(toolName, mcpServer, mcpTool);
      if (text) {
        addMessage('tools-messages', 'tool-call', text);
      }
    },
    onError(err) {
      assistantDiv.textContent = `⚠️ エラー: ${err}`;
      assistantDiv.style.color = '#f85149';
    },
  });

  setFormLoading('tools-form', false);
});

// ─── MCP サーバーデモ ───

let mcpServersData = [];

async function loadMcpInfo() {
  try {
    const res = await fetch('/api/mcp/info');
    if (!res.ok) return;
    const data = await res.json();
    mcpServersData = data.servers || [];

    const container = document.getElementById('mcp-servers');
    if (!container) return;

    container.innerHTML = mcpServersData.map(server => `
      <div class="mcp-server-card">
        <div class="mcp-server-header">
          <label class="mcp-server-toggle">
            <input type="checkbox" value="${server.id}" checked>
            <span class="mcp-server-icon">${server.icon}</span>
            <span class="mcp-server-name">${server.name}</span>
          </label>
        </div>
        <p class="mcp-server-desc">${server.description}</p>
        <div class="mcp-sample-prompts">
          ${server.sample_prompts.map(p => `
            <button type="button" class="mcp-sample-btn" data-prompt="${p}">${p}</button>
          `).join('')}
        </div>
      </div>
    `).join('');

    // サンプルプロンプトクリックで入力 & 送信
    container.querySelectorAll('.mcp-sample-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const input = document.getElementById('mcp-input');
        input.value = btn.dataset.prompt;
        document.getElementById('mcp-form').dispatchEvent(new Event('submit'));
      });
    });
  } catch { /* ignore */ }
}

loadMcpInfo();

document.getElementById('mcp-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const input = document.getElementById('mcp-input');
  const prompt = input.value.trim();
  if (!prompt) return;

  // 有効な MCP サーバー ID を取得
  const servers = Array.from(document.querySelectorAll('#mcp-servers input[type="checkbox"]:checked'))
    .map(cb => cb.value);

  input.value = '';
  addMessage('mcp-messages', 'user', prompt);
  setFormLoading('mcp-form', true);

  const assistantDiv = addMessage('mcp-messages', 'assistant', '');

  await streamRequest('/api/mcp/chat', { prompt, servers }, {
    onDelta(content) {
      assistantDiv.textContent += content;
      assistantDiv.parentElement.scrollTop = assistantDiv.parentElement.scrollHeight;
    },
    onDone() {},
    onToolStart(toolName, mcpServer, mcpTool) {
      const text = formatToolCall(toolName, mcpServer, mcpTool);
      if (text) {
        addMessage('mcp-messages', 'tool-call', text);
      }
    },
    onPermissionRequest(approvalId, kind, toolName, toolArgs) {
      const container = document.getElementById('mcp-messages');
      const div = document.createElement('div');
      div.className = 'message permission-request';

      // コマンド内容を整形
      let argsDisplay = '';
      if (toolArgs) {
        try {
          const parsed = JSON.parse(toolArgs);
          const cmd = parsed.command || parsed.content || toolArgs;
          argsDisplay = `<pre class="permission-command"><code>${cmd.replace(/</g, '&lt;')}</code></pre>`;
        } catch {
          argsDisplay = `<pre class="permission-command"><code>${toolArgs.replace(/</g, '&lt;')}</code></pre>`;
        }
      }

      div.innerHTML = `
        <div class="permission-header">
          <span class="permission-icon">⚠️</span>
          <span class="permission-text"><strong>${kind}</strong> 操作の実行許可が求められています（${toolName || 'unknown'}）</span>
        </div>
        ${argsDisplay}
        <div class="permission-buttons">
          <button class="permission-approve" data-id="${approvalId}">✅ 許可</button>
          <button class="permission-deny" data-id="${approvalId}">❌ 拒否</button>
        </div>
      `;
      container.appendChild(div);
      container.scrollTop = container.scrollHeight;

      div.querySelector('.permission-approve').addEventListener('click', async (e) => {
        await fetch('/api/mcp/approve', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ approval_id: approvalId, approved: true }),
        });
        div.innerHTML = `<span class="permission-icon">✅</span> <strong>${kind}</strong> 操作を許可しました`;
        div.className = 'message permission-approved';
      });

      div.querySelector('.permission-deny').addEventListener('click', async (e) => {
        await fetch('/api/mcp/approve', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ approval_id: approvalId, approved: false }),
        });
        div.innerHTML = `<span class="permission-icon">❌</span> <strong>${kind}</strong> 操作を拒否しました`;
        div.className = 'message permission-denied';
      });
    },
    onError(err) {
      assistantDiv.textContent = `⚠️ エラー: ${err}`;
      assistantDiv.style.color = '#f85149';
    },
  });

  setFormLoading('mcp-form', false);
});
