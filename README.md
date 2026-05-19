# GitHub Copilot SDK デモアプリケーション

[github-copilot-sdk](https://github.com/github/copilot-sdk) の主要機能を Web ブラウザ上でデモする FastAPI アプリケーションです。

## 🎯 デモ内容

| デモ | 説明 | SDK 機能 |
|------|------|----------|
| 💬 チャット | ストリーミングチャット | `create_session(streaming=True)` + SSE |
| 🔨 コード生成 | 自然言語からコード生成 | `system_message` によるタスク特化 |
| 🛠️ カスタムツール | LLM がツールを自動呼び出し | `@define_tool` + Function Calling |

## 🚀 セットアップ

### 前提条件

- GitHub Copilot のアクセス権を持つ GitHub アカウント
- Dev Container 対応の VS Code（推奨）

### 1. Dev Container で開く

このリポジトリを VS Code の **Dev Containers** で開きます。自動的に以下がインストールされます:

- Python 3.12
- Node.js
- GitHub CLI
- Copilot CLI (`@github/copilot`)
- Python 依存パッケージ

### 2. 認証モードの選択

このアプリには2つの認証モードがあります:

#### レガシーモード（デフォルト）

環境変数または Copilot CLI のログイン情報を使用します。ログイン不要でそのまま使えます。

```bash
# Copilot CLI にログイン
copilot auth login

# または環境変数で設定
cp .env.example .env
# .env を編集して GITHUB_TOKEN を設定
```

#### OAuth モード（マルチユーザー対応）

GitHub OAuth App を使い、各ユーザーが自分の Copilot サブスクリプションでデモを利用できます。

> **📌 以下の設定はアプリ提供者（デプロイする人）が1回だけ行います。**
> ユーザーは Web UI の「GitHub でログイン」ボタンを押すだけで利用できます。

**アプリ提供者の準備:**

1. [GitHub OAuth App を作成](https://github.com/settings/applications/new):
   - **Application name**: 任意（例: `Copilot SDK Demo`）
   - **Homepage URL**: `http://localhost:8000`
   - **Authorization callback URL**: `http://localhost:8000/auth/callback`

2. `.env` に設定:
```bash
cp .env.example .env
# .env を編集
GITHUB_OAUTH_CLIENT_ID=your_client_id
GITHUB_OAUTH_CLIENT_SECRET=your_client_secret
SESSION_SECRET_KEY=your_random_secret_key
```

**ユーザーの操作:**

1. ブラウザで http://localhost:8000 を開く
2. 「GitHub でログイン」ボタンをクリック
3. GitHub の認可画面で「Authorize」を押す → 自動でデモ画面に戻る

> ⚠️ ユーザーには GitHub Copilot のサブスクリプション（Free 含む）が必要です。
> 未契約の場合は警告が表示されます。

### 3. 依存関係のインストール

このプロジェクトは [uv](https://docs.astral.sh/uv/) でパッケージを管理しています。

```bash
# uv のインストール（未インストールの場合）
curl -LsSf https://astral.sh/uv/install.sh | sh

# 依存関係を同期（.venv が自動作成されます）
uv sync
```

### 4. サーバー起動

```bash
uv run python -m ghcp_sdk_demo
```

ブラウザで http://localhost:8000 を開きます。

## 📁 プロジェクト構造

```
ghcp_sdk_demo/
├── __init__.py          # パッケージ
├── __main__.py          # uvicorn 起動
├── app.py               # FastAPI アプリ + ライフサイクル管理
├── auth.py              # GitHub OAuth 認証ルート + Copilot 契約確認
├── crypto.py            # トークン暗号化（AES-256-GCM）
├── session_store.py     # サーバー側セッション管理
├── client_manager.py    # ユーザーごとの CopilotClient 管理
├── dependencies.py      # FastAPI 依存関係（認証・クライアント取得）
├── demos/
│   ├── chat.py          # チャットデモ（SSE ストリーミング）
│   ├── codegen.py       # コード生成デモ
│   └── tools.py         # カスタムツールデモ（@define_tool）
└── static/
    ├── index.html       # メインページ
    ├── style.css        # スタイル
    └── app.js           # フロントエンド（SSE 受信 + 認証 UI）
```

## 🔧 技術スタック

- **バックエンド**: FastAPI + uvicorn
- **AI**: GitHub Copilot SDK (`github-copilot-sdk`)
- **認証**: GitHub OAuth App（オプション）
- **フロントエンド**: バニラ HTML/CSS/JS（外部フレームワーク不使用）
- **通信**: Server-Sent Events (SSE) によるストリーミング

## 📝 環境変数

| 変数 | 説明 | デフォルト |
|------|------|-----------|
| `GITHUB_TOKEN` | GitHub 認証トークン（レガシーモード） | Copilot CLI のログインユーザー |
| `COPILOT_MODEL` | デフォルトモデル | `gpt-4.1` |
| `GITHUB_OAUTH_CLIENT_ID` | OAuth App Client ID（OAuth モード） | 未設定 |
| `GITHUB_OAUTH_CLIENT_SECRET` | OAuth App Client Secret（OAuth モード） | 未設定 |
| `SESSION_SECRET_KEY` | セッション署名キー | 自動生成 |

## ライセンス

ISC
