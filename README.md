# Knockpit

**Ten Claude Code chats are running. Which one is waiting for you?**

Knockpit is a small spaceship on your screen. Every chat is a crew member: the ones at the stations are working, the one leaning on your console
has a question. Answer it right there and it walks back to work.

![The deck: five chats are working, one asks a question, two wait in line, two are done](docs/img/deck.png)

![Answering a question: the crew member goes back to work and the next one comes forward](docs/img/knockpit.gif)

- **Who needs you, first.** Questions, permission requests, guessed questions and stuck chats, the most urgent one in front.
- **Answer from the screen.** Optional: one Claude Code hook brings question windows here. You can still answer in the chat, whoever is first counts.
- **What everybody is doing.** Current step, plan, helpers, sent files with preview, and a summary when done.
- **Find any chat again.** Search through all chats and days.
- **Notifications** on Windows, macOS and Linux, if you want them.
- **Costs no tokens and stays on your computer.** Knockpit reads the files that Claude Code writes anyway. No account, no telemetry, no dependencies.

## Try it

[Open the demo in your browser](https://mustafaayverdi.com/knockpit/): made-up chats, nothing to install.

You need Python 3.11 or newer.

```sh
pipx install git+https://github.com/locko6634-mustafa/knockpit
knockpit --demo    # made-up chats, reads and changes nothing
knockpit           # your own chats
```

With uv: `uv tool install git+https://github.com/locko6634-mustafa/knockpit`

A window opens. Chats from the terminal, the desktop app and the IDE extensions appear by themselves, because they all write the same files.

### Answer questions from the screen

Switch it on in the settings, or:

```sh
knockpit hook install                  # for all projects
knockpit hook install --project .      # only for this one
knockpit hook remove                   # with --project if you installed it that way
```

This adds one `PermissionRequest` hook for `AskUserQuestion` to your Claude Code settings, keeps a copy of the file before the change, and works for chats started
afterwards. If Knockpit is closed or you do not answer, the normal question window stays as it is. Permission requests are only shown, never answered.

### Useful to know

| | |
|---|---|
| `knockpit --no-window` | prints the address instead of opening a window |
| `knockpit --port 47700` | another port |
| `~/.knockpit/config.json` | names for projects and other settings, see [docs/contract.md](docs/contract.md#settings-file) |
| Languages | English and Turkish, in the settings |
| Uninstall | `knockpit hook remove` (once more with `--project DIR` for every project you added it to), `pipx uninstall knockpit`, delete `~/.knockpit` |

## How it decides

Short version: an open question window means waiting, a `busy` session means working, a question at the end of the last message means *probably* waiting,
a finished turn means done. The first rule that fits wins, and guesses are marked as guesses. No model is asked.
The full table, the limits of each place on the ship and the security notes are in [docs/how-it-decides.md](docs/how-it-decides.md).

## Known limits

- **It reads files whose format is not documented.** An update of Claude Code can change them. Then chats show up as "unclear", and open chats are read from
  the documented `claude agents --json`.
- **"Done" is what the chat says.** Knockpit does not check the work.
- **Questions in plain text are guessed**, best in English and Turkish. They cannot be answered directly: Knockpit opens a new chat with your answer, and that chat passes it on.
- **Tested how far:** Windows and Linux (Ubuntu under WSL) by hand and with automatic tests. macOS only with automatic tests: nobody has looked at it on a real Mac yet.
  Answering from the screen was tried with Claude Code 2.1.358 in the terminal and through the interface that the desktop app uses, but not in the desktop app itself.
- Only chats on this computer. Cloud sessions are not visible.

## Similar projects

[Pixel Agents](https://github.com/pixel-agents-hq/pixel-agents) shows agents as characters in a pixel office, and
[pixtuoid](https://github.com/pixtuoid/pixtuoid) is a cozy pixel office for coding agents. Both came before Knockpit and inspired the idea of showing agents as people. If you
want a lively office, look at them first. Knockpit shares no code or drawings with them and concentrates on one thing: what is waiting for *you*, and answering it.

## Development

```sh
python -m unittest discover -s tests          # server, Python standard library only
node --test tests/web/*.test.mjs                # page, needs Node 22 and Chrome
PYTHONPATH=src python -m knockpit --demo
python art/build.py                           # draws all images again, needs numpy and Pillow
```

The page is plain HTML, CSS and JavaScript modules without a build step. `src/knockpit/web` also runs from any static host, where it shows the demo; on `localhost` add `?demo` to the address.
Tests use made-up chats only; please keep it that way.

## License

[MIT](LICENSE). Fonts under the SIL Open Font License, see [THIRD_PARTY.md](THIRD_PARTY.md).
Knockpit is an independent project and is not affiliated with Anthropic.
