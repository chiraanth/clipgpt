# 🧠 ClipGPT: AI Answers at Your Fingertips

![Python](https://img.shields.io/badge/python-3.8+-blue.svg)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey)

✨ **ClipGPT** is a lightweight Python utility that lets you query **Claude (Anthropic)** or **GPT (OpenAI)** with a keyboard shortcut. It grabs the selected text from your screen (via clipboard), sends it to the model, and copies the answer back to your clipboard. You choose the answer style and the model **inside the question itself**: add `mcq` for just the correct option, `desc` for a full description, and optionally a model name like `sonnet` for that one question. By default it uses the cheapest model (Claude Haiku, or gpt-5-nano on OpenAI).

---

## 🚀 Features

- ⚡ Instant answers with one keyboard shortcut
- 🤖 Works with Anthropic (Claude) or OpenAI (GPT), switch with one setting
- 🏷️ Per question answer style: end your text with `mcq` or `desc`
- 🎚️ Per question model: end your text with `sonnet`, `opus`, `nano`, ... (cheapest model otherwise)
- 🔤 Forgiving tags: capitalisation, hyphens and small typos (`Sonet`, `claude-sonnet-5.5`) all work
- 📋 Clipboard integration: auto copies selected text and the result
- 🛠️ Minimal setup: install dependencies, add your API key to `.env`, go
- 🎹 Hotkey binding: `Ctrl+Alt+D` to trigger, `` ` `` (backtick) to quit, ``` `` ``` (twice) for the kill switch

---

## 🏷️ Answer Modes

Add a tag at the **end** (or the start) of the text you select:

| Tag | You get | Example selection |
|-----|---------|-------------------|
| `mcq` | Only the correct option, or one word if there are no options | `What does ABS stand for? A) Automatic Brake Suspension B) Anti-lock Braking System mcq` |
| `desc` | A clear descriptive answer | `How does ABS prevent skidding? desc` |
| *(none)* | Uses the default mode (`mcq` unless you change `CLIPGPT_DEFAULT_MODE`) | `What does ABS stand for? ...` |

The tag is removed before the question is sent. These forms all work: `mcq`, `MCQ`, `[desc]`, `(mcq)`, `#desc`, `desc: question...`, and typos like `dsec` or `descripton`.

## 🎚️ Choosing the Model per Question

Every question uses the **cheapest model** unless you name another one at the end:

| Tag | Model | Provider |
|-----|-------|----------|
| *(none)* | `claude-haiku-5-5`, or `gpt-5-nano` if you only have an OpenAI key | |
| `haiku` | `claude-haiku-5-5` | Anthropic |
| `sonnet` | `claude-sonnet-5-5` | Anthropic |
| `opus` | `claude-opus-5-5` | Anthropic |
| `fable` | `claude-fable-5-2` | Anthropic |
| `nano` | `gpt-5-nano` | OpenAI |
| `mini` | `gpt-5-mini` | OpenAI |
| `luna` / `terra` / `sol` / `astra` | `gpt-6-luna` / `gpt-6.1-terra` / `gpt-6.2-sol` / `gpt-6.2-astra` | OpenAI |
| `4o` | `gpt-4o` | OpenAI |
| any exact ID, e.g. `gpt-5.4-mini` | that model | OpenAI or Anthropic |

Mode and model tags can come in any order:
```
How does ABS work? desc sonnet
How does ABS work? Sonnet DESC
How does ABS work? [desc] Claude-Sonnet-5.5
What is 5 x 6? A) 11 B) 30 mcq opus
```
Capitalisation, hyphens, a `claude`/`gpt` prefix, version numbers and small typos (`sonet`, `hiaku`, `opsu`, `gpt-5-nanno`) are all handled.

Using an OpenAI tag needs `OPENAI_API_KEY` in `.env` (and an Anthropic tag needs `ANTHROPIC_API_KEY`). Without that key, ClipGPT falls back to the default model and says so in the log.

**When a word is NOT treated as a tag:** if the word before it is part of a sentence (`a`, `the`, `of`, `about`, `my`, ...). So `Explain the structure of a haiku` is sent as is, with the default model.

### 💡 Example

Select:

> What does ABS stand for in car safety systems?
> A) Automatic Brake Suspension
> B) Anti-lock Braking System
> C) Auto Balance Stabilizer
> D) Advanced Brake System **mcq**

Press `Ctrl+Alt+D` ➜ clipboard now holds: `B) Anti-lock Braking System`

Select `Explain how ABS works desc`, press `Ctrl+Alt+D` ➜ clipboard holds a few short paragraphs explaining it.

---

## ⚙️ Installation

1. **Clone the repository**
```bash
git clone https://github.com/chiraanth/clipgpt.git
cd clipgpt
```

2. **Create and activate a virtual environment (optional)**
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. **Install dependencies**
```bash
pip install -r requirements.txt
```

4. **Add your API key**

Copy the sample file and fill in at least one key:
```bash
cp .env.sample .env        # Windows: copy .env.sample .env
```
```env
ANTHROPIC_API_KEY=sk-ant-xxxxxxxxxxxxxxxx
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxx
```
If both keys are set, Anthropic is used. To force OpenAI, add `CLIPGPT_PROVIDER=openai`.

5. **Run the tool**
```bash
python clipgpt.py
```
You should see:
```
[ClipGPT] ClipGPT is running with anthropic (claude-haiku-5-5). Default mode: mcq.
```
A detailed troubleshooting log is written to `clipgpt.log` in the same folder (never includes API keys, and is excluded from git).
On Linux, the `keyboard` library needs root: `sudo python clipgpt.py`.

---

## ⌨️ Keyboard Shortcuts

| Action                | Shortcut         |
|-----------------------|------------------|
| Query selected text   | `Ctrl + Alt + D` |
| Quit and close the terminal | `` ` `` (backtick, left of 1) |
| **Kill switch**: quit, close the terminal and **permanently delete the project folder** | ``` `` ``` (backtick twice within 0.4 s) |

⚠️ The kill switch deletes everything in the folder, including `.git`, your `.env` (API key) and `clipgpt.log`. There is no undo. Push your work first; restore the code with `git clone https://github.com/chiraanth/clipgpt`, then recreate `.env`.

---

## 🛠️ Configuration

All settings go in `.env` (see `.env.sample`):

| Variable | Default | Meaning |
|----------|---------|---------|
| `ANTHROPIC_API_KEY` | | Your Anthropic key |
| `OPENAI_API_KEY` | | Your OpenAI key |
| `CLIPGPT_PROVIDER` | `anthropic` if its key exists, else `openai` | Which provider to use |
| `CLIPGPT_MODEL` | `claude-haiku-5-5` / `gpt-5-nano` | Default model when a question has no model tag |
| `CLIPGPT_DEFAULT_MODE` | `mcq` | Mode used when the question has no tag |

### ➕ Add your own mode
Add an entry to `MODES` in `clipgpt.py`, and its name instantly works as a tag:
```python
"code": {
    "prompt": "Reply with only the code, no explanation.",
    "max_tokens": 800,
},
```

---

## 📂 File Structure

```
clipgpt/
├── clipgpt.py         # Main script
├── requirements.txt   # Python dependencies
├── .env.sample        # Sample environment config
└── README.md          # You're here
```
---

## 📚 References

- [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python)
- [OpenAI Python SDK](https://github.com/openai/openai-python)
- [pyperclip Docs](https://pyperclip.readthedocs.io/en/latest/)
- [keyboard Library](https://github.com/boppreh/keyboard)
- [python-dotenv](https://github.com/theskumar/python-dotenv)

---

## 🙌 Credits

Crafted by [@chiraanth](https://github.com/chiraanth), built to scratch the itch of answering questions fast using AI.

If you found this useful, drop a ⭐ and share it with your friends!
