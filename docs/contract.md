# Server and page

The page talks to the server only through this. A change here changes both sides and their tests together. All times are ISO 8601 in UTC, texts are in
the chosen language.

## Snapshot

`GET /api/snapshot`, and `event: snapshot` on `GET /events` after every change:

```
{ time, lang, settings: {lang, notify, notifyMaybe, openIn}, notifyError,
  reading: {state: ok|partial|none, unreadable, reason},
  jobs: [job, ...],                       most urgent first
  projects: [{id, name, last}],           latest first
  upcoming: [{time, title}] | null }

job:      { id, project, projectName, name, status: waiting|problem|working|unclear|done, since, start, open,
            question | null, problem: {text, detail} | null, current: {text, time, source} | null,
            steps: [{text, state: done|now|left}], helpers: [{name, state: working|done|stopped}],
            result, files: [{kind, name, id, exists, preview}], filesNote }
question: { text, certain, kind: question|permission, window, parts: [{text, multi, options: [{name, description, recommended}]}],
            reason, mark, raw, held }
```

`held` is set while the hook waits: only then does an answer reach the chat directly. `mark` names this very question, also when the same words are asked again; an answer to an older mark is refused.

## Requests

| Request | Body | Answer |
|---|---|---|
| `POST /api/answer` | `{job, mark, picks: [{options: [number], text}]}` | `way` |
| `POST /api/message` | `{job, text}` | `way` |
| `POST /api/stop` | `{job}` | `way` |
| `POST /api/dismiss` | `{job, mark}` | `{ok}` |
| `POST /api/start` | `{project, text}` | `{opened, text}` |
| `POST /api/reveal` | `{job, file}` | `{opened}` |
| `POST /api/settings` | changed settings | all settings |
| `POST /api/hook` | `{on}` | like `about` |
| `POST /api/usage-page` | `{}` | `{opened}` |
| `GET /api/about` | | `{version, hook: {on, file, error}, settings}` |
| `GET /api/search?q=` | | `{results, index}` |
| `GET /api/history?before=` | | `{days, index}` |
| `GET /api/chat/ID` | | `{id, name, project, projectName, first, last, command, messages, files}` |
| `GET /api/usage` | | `{limits: [{time, resets}]}` |
| `GET /api/preview/ID/FILE` | | text, table or document |
| `GET /api/file/ID/FILE` | | the file, with `Range` |
| `GET /api/health` | | `{app, version}`, needs no cookie |

`way` is `direct` (the chat has it), `chat` (`{opened, text}`: a new chat was opened with the text) or `terminal` (`{text, command}`).
Errors are `{error}` with a matching status; 401 means that the browser has no cookie.

`POST /hook/question` and `POST /hook/ticket` belong to the command line and are signed, see `auth.py`.

## Settings file

`~/.knockpit/config.json` (`KNOCKPIT_HOME` changes the folder). All keys are optional:

| Key | Meaning |
|---|---|
| `lang` | `en` or `tr` |
| `notify`, `notifyMaybe` | notifications, also for guessed questions |
| `openIn` | `desktop` or `terminal` |
| `projects` | names for folders: `{"C:/code/shop-v2": "Shop"}` or `{"shop-v2": "Shop"}` |
| `claudePath` | where `claude` is, if it is not on the `PATH` |
| `upcomingFile`, `upcomingFields` | a JSON list with planned work, and the names of its time and title fields |
| `dismissedFile` | a JSON object `{chat id: text}` with questions that another tool has marked as answered |
