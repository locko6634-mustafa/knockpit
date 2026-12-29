# How Knockpit decides

Claude Code writes every chat to a file in `~/.claude/projects` and the state of every open chat to `~/.claude/sessions`. Knockpit reads these
files as they grow. It asks no model and costs no tokens. The first rule that fits wins:

| # | What is found | Shown as |
|---|---|---|
| 1 | The optional hook is holding a question window | Waiting, can be answered on the screen |
| 2 | A question window (`AskUserQuestion`) without an answer, in an open chat | Waiting |
| 3 | The session is `busy`, or a helper (subagent) wrote in the last 90 seconds | Working |
| 4 | The session is `waiting`, for a permission or a dialog | Waiting, answer it in the chat |
| 5 | A row of the file cannot be read | Unclear |
| 6 | A question window that was still open when the chat was closed, or a last message that ends with a question to you | Waiting |
| 7 | An error of the service, for example the usage limit | Stuck |
| 8 | You stopped it, or the chat was closed in the middle of the work | Stuck |
| 9 | The turn has ended | Done |
| 10 | None of these | Unclear |

**Questions in plain text are guesses.** Without a question window, Knockpit looks for a question in the last paragraph: a question mark, or phrases
such as "let me know which one you prefer". Polite endings ("Anything else?") do not count. Guesses are marked as such, come after sure questions,
make no notification unless you turn that on, and have a "Not a question" button. English and Turkish are covered; in other languages only the
question mark is.

**"Done" is what the chat says.** Nobody checked the work, and the screen says so.

**A question in the middle of the work** ("Is it running? Let me check.") only counts when the turn ended normally. After a usage limit, an interruption or a closed chat, the chat is shown as stuck instead.

**A permission request** shows the command, file or address of the tool that is waiting, word for word. A tool that has none of these, such as one of an MCP server, is shown by its name. When several tools have no result yet, the file does not say which one the window is about, so all of them are shown, up to ten; `[… +N …]` counts the rest. From a text over 2,000 characters the middle is left out, and `[… N …]` says how much. The window in the chat itself is what counts.

**Two sources for open chats.** The session files are not a documented format. When they are missing or change their shape, Knockpit asks the
documented command `claude agents --json` instead. A newer answer wins over an older one.

**How long chats stay:** waiting, stuck and unclear ones for 72 hours; finished ones, and ones you stopped yourself, for 24 hours.

## Who stands where

| Place | Limit | When there are more |
|---|---|---|
| Your console | 1, the most urgent one, or the one you picked | the next 3 stand in line, then "N more" |
| Stations | 8 working chats, each keeps its station | "N more working" |
| Shelf | the 2 that finished last | "N more" |
| "Done!" at the console | the last one that finished in the past 10 minutes | |
| Pods | 3 chats that are finished but still open | "N more" |

The numbers on the board at the top always count everybody and open the full list.

## Answering from the screen

This part is optional. "Answer questions from this screen" in the settings, or `knockpit hook install`, adds one
[`PermissionRequest` hook](https://code.claude.com/docs/en/hooks) for `AskUserQuestion` to your Claude Code settings. When a chat opens a question window,
Claude Code starts the hook and shows its own window at the same time; whoever is first answers.

- You answer in Knockpit: the hook returns your choice, the chat goes on.
- You answer in the chat: Knockpit sees the answer in the file and lets the hook go.
- Knockpit is not running, is closed, or nobody answers: the hook ends without a word and the normal window stays as it is.

The hook never answers permission requests. `knockpit hook remove` takes out its own entry. All other settings stay as they are; the file is written again with an indent of two spaces, and a copy of the version before is kept in `~/.knockpit/backup`.

A question in plain text has no window that could be answered. For those, Knockpit opens a **new** chat with your answer written in it. That chat passes it
on after you press send. In terminal mode you get the text and the `claude --resume` command.

## Security

- The server listens on `127.0.0.1` only and needs a cookie. The cookie comes from a ticket in the address that `knockpit` opens; a ticket works once. The cookie is made anew at every start, so a page from before asks you to run `knockpit` again; the window that opens signs in the old page too. Browsers send cookies to every port of `127.0.0.1`, so while Knockpit runs do not open a local server of another user of this computer in the same browser.
- One server per data folder: a second `knockpit` opens the one that is running. The hook checks that it talks to that server before it sends a question.
- Requests with a foreign `Host` or `Origin` are refused; changes also need a JSON body from the page itself.
- The hook and the server prove to each other that they know a key in `~/.knockpit/key` (readable only by you).
- Files sent by a chat are opened by an id, only from ordinary folders on this computer. Web pages among them run in a sandbox without scripts.
- For the search, `~/.knockpit/archive.db` keeps a copy of the texts of your chats, readable only by you. A chat that Claude Code deletes leaves it at the next reading. To delete the copy, stop Knockpit and delete the file; it is made again at the next start.
- Notifications hand the name of the chat and its question to the system. On Linux `notify-send` takes them as arguments, which other users of the computer can see in the list of processes for a moment. Turn notifications off if that matters.
- What this does not protect against: other programs that already run under your own account can read the key, just as they can read `~/.claude`.
