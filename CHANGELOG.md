# Changelog

What changed in each release, newest first.

## 0.4.0 -- 2026-12-27

A new show can be started entirely in the page, every change to a plan can be backed out, and the web page and Watch are safer to leave running on a venue network.

- **Start a show in the page.** After **New show...**, step 02's **New file** makes `input.csv` with its columns and no rows, and **+ Add row** types the list. Step 04 gains optional **Busses** and **Outputs** cards with **New file**, which become the editable tables; with no plan yet, **Save** writes the sheet only and a build lays it on. A list with columns and no rows is an INFO, not an error. A column Atoo does not read (`Desc`, `Mic`, `Stand`) is named in a NOTE on step 02 and in the build, so a column meant as `model` is noticed. Input-list headers match without regard to case, and `phantom` accepts `yes` and `no`.
- **Build Changes.** A Save in step 04's tables is instant and needs no model. **Build Changes** then asks the model what your conventions give only the rows you saved, previews them with the spillover (every bus, DCA or mute group that gains them) and what keeping them writes, and **Keep in plan.json** writes it. A change that would move something you did not touch is refused whole, and says what would move. `atoo build-changes` does the same from a terminal.
- **A way back for every write to `plan.json`.** A rebuild, a Save in the tables, Build Changes, **Keep this in the show** on Apply, and `atoo presets --expand` each keep the plan they replace as `plan.previous.json`, say what changed against it, strip by strip, and offer **Back out**. The plan records how it was made (`made_from`), and **Rebuild Plan** says what it discards. `atoo save` lays sheets edited in another program onto the plan.
- **Keep this in the show.** A patched change can be kept: the Patch preview offers to put it into `plan.json` and every sheet it touches, so the next rebuild does not lose it.
- **Four levels of finding.** **NOTE** joins ERROR, WARNING and INFO for a decision Atoo made and says, where your files were silent. The critic's findings are INFO under **Advice**; a line you quoted that is still missing stays a WARNING. A non-ASCII name is written with plain letters, said at NOTE. Every finding has a code with its meaning on one generated page ([Finding codes](docs/user/finding-codes.md)).
- **`--intent` carries out more of what the conventions state.** A stated order of channels within a category, and the members a bus, DCA or mute group line names, are laid out by Atoo's code. A socket stated in words (`A20`, `SB A 3`, "the left stage box") is read the same way by every part that reads a sentence, and a patch column of `A20` or `SB A 3` is an AES50 socket.
- **Patch.** The preview shows only the change; its findings go to Findings, once, and its tiles open a **Detail** with each value now and after. A refused preview says why and what it would have written. `patch --confirm` writes the change set its preview compiled. `OFF` unpatches a channel, a removed output is switched off, and `--show` finds a show by name.
- **Outputs.** `outputs.csv` carries the monitors as rows (`Monitor 1` the phones, `Monitor 2` the monitor speakers) with what each listens to. The Outputs table splits a run that an edit breaks. The phones Matrix needs no socket, and a channel that is broadcast only is a NOTE. Two busses the desk names alike are told apart.
- **Apply.** Preview names a channel the desk names on its input socket. Readback compares values by unit, and an apply that loses the desk or is stopped files what landed, so Undo reverses it.
- **Watch** says the desk is not answering (`W006`, one ERROR) instead of ALL OK, and the page refuses an unreachable desk. Stop then Start leaves one loop reading the desk, and the page's findings log and each tab's queue are bounded. The OSC client takes answers from the desk only, and Watch and Capture say when what answered is not the desk expected.
- **Safer on a network.** The web page's write controls answer only the laptop it runs on; another computer opened with `--host` can watch, read-only, and nothing else. A request body is capped at 4 MB, the page escapes quotes and markup in what it draws, show files are written whole (a write that fails leaves the old file), and a capture is all or nothing.
- **Model providers.** A model call is retried once before the reply starts, has one timeout, and reports a stream that ended early as that, not as a short reply.
- **Plans from before.** A plan written with the old per-output `socket` key gets a plain ERROR saying to rebuild it; Atoo no longer reads the old form.
- **Build's page.** The input list has no Skip box and has a **Print** page. A Plan row's Remove removes the input-list row and no longer adds a blank one. A Save goes one at a time. Wording is American throughout ("color", "journaled").
- **The guide** says plainly that Watch checks the desk against the show's plan, and what the plan, the sheets and a capture are each for.

## 0.3.0 -- 2026-11-03

Let the model say less: with `--intent` the model states only what your files leave open and Atoo's own code builds the rest, which is what lets a local model through Ollama build a show. **Every local model is experimental; Claude is the recommended default.**

- **Build and Patch with `--intent`.** `atoo build --intent` and `atoo patch --intent` ask the model for a short intent instead of the full reply. Atoo's code writes one channel for every input-list row, in the list's order, with what the row says (source, microphone, phantom power, category, preset, and the socket it states). The model writes only what the list cannot say: a stereo pair, a strip your conventions name differently, the DCAs, mute groups, busses and outputs your conventions ask for (with their members, by category or by name), the strip order by category, and the settings each category gets. Code works out the strips, a socket for every row that names none, the numbers and every range, and says each choice at INFO. No separate rewrite of the conventions (`atoo resolve`) is needed. The result is the same kind of plan, verified and written like any other build. `--intent` sits beside the default form until it does as well.
- **`--intent-steps`** asks for the same intent in three shorter calls instead of one: the categories and exceptions; the busses and their sends; the DCAs, mute groups and outputs. Each call writes only its own part, is checked against what the calls before it built, and is repaired once on its own. Every call starts with the same prompt prefix, so a local model reads it once. It implies `--intent` and is the default for a local model (Ollama, or the `api` provider on a host on this machine or network); `--no-intent-steps` asks in one call. Claude, and a remote `api` host, ask in one call unless you give it. The build says which at INFO.
- **Code applies what the conventions state.** With `--intent`, a rule your conventions state is carried out by Atoo's code, not left to the model: a strip order stated by category is laid out that way; a stated output socket is read from the line that names the object; a high-pass stated for one side of a joined pair, or a pair the conventions keep apart, stays two mono channels; an L/R pair that cannot be joined is one stereo channel through a USER PATCH pair; an aux strip the conventions ask for by name is built when the reply leaves it out; rows with no socket overflow to a named stage box; a group keeps its other members when one is missing; and an output that repeats a bus on its own sockets is one object. A socket only the model chose never wins over one your files state.
- **Local models through Ollama are experimental.** `ATOO_AI_PROVIDER=ollama` builds and patches with a model on your own machine: no key, no account, nothing leaves the laptop. **Every local model is experimental, and Claude is the recommended default.** The strongest local model we have measured so far is `qwen2.5-coder:14b` with `--intent-steps`: it passes all twenty of our test shows with 99% of what we check right, but on five shows held back from all tuning it built one fully, with 88% right. Its most common miss on an unseen show is socket placement (a bus's output or an input on a different socket from the one your conventions ask for), so check the sockets in the plan first, and expect more to check than with Claude. [Setting up an AI provider](docs/user/ai-provider.md#a-local-model-with-ollama) lists the models tested, the settings to use (`ATOO_AI_MODEL`, `ATOO_AI_NUM_CTX=24576`, `ATOO_AI_TIMEOUT=1800`), and Ollama's cloud models, which are untested.
- **Build's sheets.** Busses, Mains and Matrix, Outputs and User signals each get a **Remove** row button, and Busses gets **Add a bus**. An Outputs row typed as a run (`USB 1-16` from `AES50-A 1-16`, or from `Bus 4 L-R`) is carried out one socket per row, and refused, naming the row, only when it cannot work. `busses.csv`'s own names win over the model's. What cannot work whatever the model replies (two rows on one strip that are not an L/R pair, a bus row or output socket the desk cannot have) is found before any model call, so the build stops with the reason and spends nothing. A bus with no output is a WARNING, not an error.
- **Capture and Apply.** A captured show rebuilds. On a Compact, capture and apply round trip: a socket's width is written before its name, output sockets the model does not have are left out with a note, two busses the desk names alike are kept apart, and every user signal is captured. A send in GRP mode is captured as `group`.

## 0.2.6 -- 2026-10-28

Capture a desk you didn't build, edit every sheet in Build with no AI, and Watch that counts clips the way the clip light does.

- **Capture a desk you didn't build.** **New show… → From a desk**, or `atoo capture`, reads a WING (or a `.snap` saved on one) into a show you can watch and edit: `input.csv`, `busses.csv`, `outputs.csv` (every patched output socket) and `user.csv` (the USR slots in use), and a plan of the desk as it is. It needs no AI and writes nothing to the desk. Effects, and a Main's or Matrix's DCAs and mute groups, come with it, and the desk's own colors are captured and shown.
- **Build: the sheets are the editor.** Build step 04 edits Channels, Busses, Mains and Matrix, Outputs, and User signals and patches in place, and **Save** updates the plan with no AI. A filled cell in `busses.csv` or `outputs.csv` wins over the conventions. The input list's `channel`, `dca` and `mute_group` columns place a channel, and a DCA or mute group takes the input list's spelling (`DRUMS`). A processed feed the conventions state (a strip and its tap) gets its USR slot from code.
- **Build carries out a dropped instruction.** With the critic on, an instruction the first plan left out, quoted word for word, is carried out in the one repair round, and the repaired plan is kept only if it verifies no worse. With no AI set up, **Build plan** and **Rebuild** are locked with the reason, and nothing on disk moves.
- **Validate and audit.** Apply writes a plan's splits and recording feeds (its direct outputs) and its USR slots, and `--confirm` reads the desk's starting values up front, as Preview does. Preview's tiles open a **Detail** in the side bar: each value now and after, and what is already on the desk.
- **Patch.** A typed change can move a running channel to another strip or swap two, set which input-list row a strip takes, renumber a bus, DCA, mute group, Main or Matrix (its sends and tags follow), make an output a Main or a Matrix, switch a running bus's preset, effect and all, and insert a channel and edit it in the same change. On a desk set up by hand, a bus, DCA, mute group, Main or Matrix the plan doesn't know is read off the desk and carried out against, and Undo restores it.
- **Watch.** A clip is what lights the clip LED: each one is counted, timed as long as the light stayed lit, and the row says what each number is (`--record-meters` saves a desk's meter stream to replay). `ACTIVE` in a condition's Channel cell (`ACTIVE ALL BUS`) limits it to strips on the show's sheets or in use on the desk, and the built-in checks use the same "active". A condition now states when to alert; **a `watch.json` without `"version": 2` is refused, with the one command that converts it.** Watch reads the Dante module's outputs, a page that joins a running watch shows every finding already there, and "Channel not in any DCA" is gone.
- **`atoo ui` starts in three lines:** the version and where it runs from, the console, and the working folder.
- **The guide is rewritten:** Getting Started from install to the command line, Capture a desk you didn't build, a Rules reference listing every check, an AI provider reference, and Reporting a problem (zip the show folder, with a reading of the desk inside).

## 0.2.5 -- 2026-10-22

Patch does what you plainly ask, the WING Rack is covered end to end, Watch is
quieter and cleaner, and the AI steps cost a fraction as much.

- **Patch carries out what you ask.** "Clear bus 5 and 6", and dropping a
  bus, a DCA, a mute group or a Main or Matrix output, are done, and Undo puts
  them back. An explicit drop of a channel wins over a strip the desk no
  longer reads as the one the plan built (the review says what it found, at
  WARNING). You can switch a running channel's preset, make a channel mono or
  stereo, and insert a channel beside an edit or a drop in the same change. A
  bus, DCA or mute group the plan does not know, because it was named by hand
  at the desk, can be cleared. An edit that would also move or re-address
  something you did not name is **refused with the objects listed, and asks
  you to name them**; it never writes them for you. Undo now restores a strip's
  settings under the model it replaced (a gate's PSE depth and fast, for
  example), and the Preview count equals what is written when a stereo pair's
  mode mirrors across.
- **Patch no longer accepts half a change.** If the model's reply says it is
  not the answer (a note that it is superseded or needs a rerun), or adds fewer
  channels than your change names or counts ("add two choir mics", or two names
  in quotes), Patch sends it back once for the whole change, and if it is still
  short it refuses and says what is missing. Nothing is written for a short
  reply.
- **Patch chooses sockets from your words.** A socket you wrote after its
  group ("A 5") is kept; one you did not name is chosen for you and said at
  INFO. A pick past the stage box (an S16 has 16 inputs) goes to the next free
  socket, and a stereo pick with no free adjacent pair goes to the first free
  pair on LCL.
- **The WING Rack is covered like the other two.** Apply's "Initialize the
  console first" switch has the Rack's initialized state, and a Rack
  Preview that took 23 s now takes about 8 s: Preview no longer asks for values
  that a model selector says do not exist (a gate or an effect slot holding
  another model) and says what it skipped. Every Preview ends with one line
  of what it read: requests, node dumps, single reads and seconds.
- **Watch.** A stage box on an AES50 port reading `UPD` is no longer a warning
  that lists every channel as silent: it is an INFO naming the device the desk
  reports and, while meters are being read, how many strips patched from the
  port carry signal. While a watch runs on the Watch tab, the page hides the
  app header and the show bar, and the Watch header and the TROUBLE or ALL OK
  bar stay pinned at the top however far you scroll. Watch says once, at Start,
  when it has no plan or one it cannot read and which checks that turns off,
  and tells you when the plan changed after Start, so a Watch that has been
  running since before a rebuild no longer judges the desk by the old routes.
  `atoo watch --findings-log FILE` writes what a session found, one line per
  pass, and the page's "Save findings" downloads the same lines. A parallel
  bus the plan states is read as asked for, and a signal that splits and
  recombines without being asked for says plainly what to change in your
  conventions.
- **Audit and Watch: a send you did not plan.** A channel's send to a bus is no
  longer reported, since adding one is an ordinary act at a desk; a send to a
  Matrix and a bus routed to a Main the plan does not list are reported at
  INFO.
- **The AI steps cost much less to repeat.** On Claude, the static part of each
  prompt is cached, so a repeated Patch, a repair and a fix-up read it back at
  a small fraction of the input price, and the desk and plan are sent in a more
  compact form (about 13% fewer input tokens measured, 32% fewer characters).
  On a live Patch corpus the cost fell from $1.72 to $0.32, with 94% of
  the input read from cache; a real show pays the cache write again after
  five idle minutes or after an apply changes the desk. Usage lines show the
  cached tokens and price them as Anthropic bills them.
- **A failed or refused AI call says so plainly.** "The AI isn't responding."
  and the provider's own reason, on the command line and in the page, for any
  failure (a spend limit, a bad key, a connection error), with the key never
  shown.
- **OpenAI-compatible hosts work properly.** `ATOO_AI_PROVIDER=api` asks the host
  for strictly structured output, retries without a field the host refuses,
  reads the host's own cost (reasoning tokens included) and cached-input
  pricing, and allows a longer read timeout for reasoning models. Set
  `ATOO_AI_PRICE_IN` and `ATOO_AI_PRICE_OUT` to see a dollar figure for a host
  that does not report one.
- **`atoo audit --dump-state` saves the stage box's device names**, and an
  offline Patch warns when they are missing. Every page of the docs site says
  which version of Atoo it describes.

## 0.2.4 -- 2026-10-21

Fixes from the first runs of the installed 0.2.3, and a faster, clearer Apply.

- **Apply: "Initialize the console first" is a switch.** Under Options, one
  switch (on by default) sets the desk to its initialized state before the
  plan is written, and says what it leaves alone: the desk's network and
  clock, expansion-card setup, meter and RTA display, monitor and solo
  listening. The typed "Disconnect output sockets the plan doesn't use" box
  is gone, and with it the page lock a bad value in that box caused.
  `atoo apply --clean-output-sockets` stops with a plain sentence and exit 2
  for a value that is not `LCL=8,A=48`-shaped, not a traceback.
- **Preview is faster, and is one step.** A preview now reads the desk in one
  "reading the desk" step instead of two, and reads the plan's current values
  by node dump rather than one address at a time (the Compact: about a third
  fewer requests). A figure a preview shows as the current value may be the
  desk's rounded readout; a number whose rounding could change what "would
  change" says is read again exactly. A real apply, its journal and Undo
  always use exact values.
- **Patch: an insert renumbers, add-after does not.** Say "insert",
  "renumber" or "make room" and the channels after the new one move down,
  each rewritten whole, in one undoable scope; "add X after Y" takes the next
  free strip and says so. A new channel is never given an input that does not
  exist on the stage box (an S16 has 16), and a line source on a stage-box
  preamp gets 0 dB unless the conventions or instructions state a gain.
  A strip a change frees is left off, not reset.
- **Patch: an overlong name no longer refuses a paid reply.** A name that is
  only a label is cut to the length it is shown at (48 for a change, 16 for
  an added channel) and the review says so at INFO. A rename in a change is
  length-checked too.
- **Every command that touches a desk or the model says which Atoo ran**
  (its version and where it is installed), warnings appear where the summary
  says they will, and preamp gains are compared on the preamp's own
  2.5 dB steps.
- **Watch hears channels again.** Clip detection now follows every channel
  (the desk keeps one meter stream per connection), the status goes to "off:
  meter data stopped" within a few seconds if the stream stops and recovers
  by itself, and a clip ends only after the level stays below -3 dBFS for
  200 ms.
- **Watch page.** The condition's info icon works on the Demo, is larger and
  blue, and sits in line with the ID; the "Drafted" tag is blue; the verdict
  bar and table headings stay at the top; Hide is a check box at the left of
  the row.
- **Audit and Watch.** A bus's, Main's and Matrix's EQ and a channel's PreSend
  EQ are checked against the plan, and a signal that splits and recombines
  on its way to a Main or Matrix is flagged unless the plan asks for it.
- **Apply: the History table's columns** give the summary the width and size
  the rest to their content.
- **The project page on PyPI links to real pages.** The README's links were
  relative (`docs/user/install.md`), which point at nothing on pypi.org; they
  are now absolute.

## 0.2.3 -- 2026-10-19

The first release on PyPI, with two fixes to the install from the first
test on a stock Mac, and a plain-English explanation of each Watch condition.

- **On PyPI.** The install is now
  `uv tool install --python 3.12 "atoo[ui]"`, with no GitHub address and no
  `git`; the commands `atoo` prints say the same.
- **The install names its Python.** `uv tool install` could choose the
  Python 3.9 that Apple's Command Line Tools put on a Mac and stop, because
  Atoo needs 3.11 or newer. Every install command now says
  `--python 3.12`, so uv uses a 3.12 it has or downloads one. That covers
  [Installing Atoo](docs/user/install.md), the README and the commands
  `atoo` itself prints.
- **`atoo` is on your `PATH` after the install.** On a new Mac account the
  command was not found until `uv tool update-shell; exec zsh`. The install
  page now has that step straight after the install.
- **Watch explains each condition.** A small `i` beside a condition's ID
  opens a plain-English sentence for the rule ("Alerts as an error when CH 1
  has its fader below -40 dB."), written from the condition's own fields,
  and it follows the row as you edit it.

## 0.2.2 -- 2026-10-19

The install is shorter, and the first release meant for PyPI.

- **Install with uv.** On a Mac or Linux the install is two commands and
  one new terminal window: the uv installer, then
  `uv tool install "atoo[ui] @ git+https://github.com/corourke/Atoo.git"`.
  uv fetches the Python Atoo needs, so there is no Homebrew, pipx or Python
  step. Homebrew with pipx still works and has a short section of its own.
  [Installing Atoo](docs/user/install.md) walks it. The checkout page now
  has you check the Python version first, which a stock Mac's 3.9 fails.
  `atoo --version` and the "needs the ui extra" hint know about a uv
  install, and say the uv command to fix it.
- **Build and Apply.** A stereo channel's two sockets switch 48V together
  on the desk, so a pair built from two input-list rows now gets one
  value: on if either row wants it, said at INFO with the row that asked.
  A passive ribbon microphone on either side of a powered pair is an
  error; an older plan with two different values is read as on-if-either
  and reported.
- **Watch and the screens.** The Hide button on a Watch row stays in one
  place and is a real touch target on a phone. Text sizes are on the
  guide's scale (11 to 16 pixels), so a few small labels are a pixel
  larger.
- **Source.** The comments and one model-prompt preamble in the public
  code read as explanations; they no longer carry the project's issue
  numbers or the name of a private document.

## 0.2.1 -- 2026-10-18

A small release on 0.2.0, from a first desk test of the installed 0.2.0 and
the first run of the public tests.

- **The public test suite runs.** `pytest` finds the tests when run as a
  bare command, as the public workflow runs it. 0.2.0's first run failed to
  collect them.
- **Audit.** `audit --plan` reads the trim, balance, invert and head-amp
  gain values the plan states, so a show that was just applied no longer
  gets warnings that those values were "unread".
- **Build.** `atoo build --show` takes the console model from the show's
  plan when `--console-model` is not given, and says so. The starter kick
  preset's file is now `Kick In.chn`, as the guide calls it.
- **Apply.** A full apply disconnects the desk's own output sockets that no
  bus, Main or Matrix of the plan is patched to (local outputs 3-8 on a
  Compact, which ship patched to busses and Mains), says which at INFO, and
  Undo puts them back. Before, they stayed as the desk shipped unless
  `--clean-output-sockets` was passed, and the audit called them leftovers.
- **Patch.** The pre-flight reads the show's input list, so
  `reconcile.not-checked` appears only when the show has none. A change that
  switches 48V on a stereo channel switches both sockets, and a change that
  would switch one side alone is refused: the desk does not take it.

## 0.2.0 -- 2026-10-16

Still early. Full applies are proven on one WING Compact; a full-size
WING has been read and watched, and a WING Rack is untested.
[Where it needs work](https://github.com/corourke/Atoo/blob/v0.2.0/docs/user/limitations.md) says what is not built
or not yet proven.

- **Python 3.11 or newer.** 0.1.0's package accepted 3.9; this one
  needs 3.11, as the install page already said. A stock Mac's `python3`
  is 3.9: [Installing](docs/user/install.md) step 3 says what to do.
- **Watch calls a clip an ERROR.** When a channel, aux, bus, Main or
  Matrix clips, Watch shows an ERROR for about a minute, restarted by
  each new clip, and says how long the clip lasted where that is known.
  It listens to the desk's meters on a connection of its own and writes
  nothing. A note on the Watch page says whether clip detection is on,
  and why not when it is off.
- **More that Watch and `audit` catch, all from what a read already
  fetches:**
  - a channel or aux in use whose signal reaches no bus, Main or
    Matrix, and one in use with nothing patched to it;
  - a strip fed from an input socket that is muted at the socket, which
    nothing on the strip shows;
  - a feedback loop through a bus, Main or Matrix used as a channel's
    input (an ERROR when every leg is open, a warning when one is
    closed);
  - an AES50 stage box whose link is not OK, or a patch to a port with
    nothing on it;
  - a muted DCA over channels in use;
  - a stereo bus, Main or Matrix patched to one side of its output pair
    only.
- **More of the plan checked against the desk, during the show too.**
  With the show's plan, Watch now says when a planned send is off or has
  changed between pre and post fader, when a planned Main route is off,
  and when a send or route is on that the plan does not have (a click
  or talk mic opened into the PA). `audit --plan`, and Watch, also
  compare 48V and bus width with the plan, and say when talkback misses
  a monitor mix the plan builds. `audit --plan` compares the high-pass,
  hi-cut, tilt and EQ as well.
- **A Virtual soundcheck switch.** A channel on its alternate input, or
  the desk's global alternate switch, is a warning, because no show
  starts that way. With Virtual soundcheck on (the Watch page, or
  `atoo watch --virtual-soundcheck`) they are reported at INFO, every
  strip still named; turned off, anything still on its alternate is a
  warning again at once.
- **Watch conditions** take sends and 48V: `send_on`, `send_db` and
  `send_mode` to a named bus, and `phantom`. A rebuild no longer drafts
  a condition the show's `watch.json` already has.
- **Watch reads more plainly.** The verdict line says where and what,
  each alert row has a Hide button that names its finding, and the
  empty table's sentence follows the console you chose.
- **Apply.**
  - Step 3 is arm and one action: Write, or Undo. The newest run in
    History has Preview undo, which shows in step 2's preview what an
    undo would change before you arm it.
  - A full build writes only the settings that differ from the desk.
    The page now counts everything a write will send, and the write
    says how many it changed and how many were already right. Straight
    after a full build, a preview proposes nothing: a stereo source's
    second socket now takes its gain from the plan.
  - After a rebuild that changed something, Build offers **Apply the
    difference**: it opens Apply with Full build chosen and the preview
    already run, once the desk has been read.
  - Choices are controls, not buttons: Full build or Patch, which
    console, the theme, Flash on new and Virtual soundcheck.
- **Patch.** The browser's Patch is one thing: type a change. Applying
  a rebuilt plan is `atoo amend`. A change whose answer leaves out
  empty sections is read rather than refused, and moving a channel to
  another strip is a move, not a removal and a new channel. A change
  can edit a channel or bus of a show built with presets (rename it, set
  its fader or mute); 0.1.0 refused every such edit. A change can also
  switch 48V and set the mic model on a running strip: the review marks
  a live 48V change, and a passive ribbon microphone left with 48V on is
  refused.
- **Apply and Watch.** The History table stays inside its card on a
  phone-width screen. A stopped watch's "Updated" line clears when the
  show or console changes, and the page no longer logs 404s with no show
  open.
- **Build.** The findings say Stale, not Ready to apply, for a plan
  older than its files. The editors keep Save and Discard at the top.
  The plan check reads a mute or fader the plan leaves unset the way
  the desk will hold it.
- **`atoo --version`** says which copy is running: the version, where
  it runs from and, for a git checkout, its branch and commit. `atoo
  ui` prints the same line and shows it in the page footer. When the
  browser part is not installed, the message names the install that
  works for that copy.
- **`atoo init`** also copies the audit demo files, and the help and
  messages point at [docs.atoo.app](https://docs.atoo.app/).

## 0.1.0 -- 2026-10-13

Early. Tested on one WING Compact; [Where it needs work](https://github.com/corourke/Atoo/blob/v0.1.0/docs/user/limitations.md)
says what is not built or not yet proven.

- **The name is Atoo.** The command is `atoo`, with
  `a2` as a short spelling of the same command; the package is `atoo`;
  the environment variables are `ATOO_*`; the settings file is
  `~/.atoo.config` and `atoo init`'s working folder `~/Documents/Atoo`.
  The audit rule ids drop their `SP-` prefix: `SP-R005` is `R005`,
  `SP-CV016` is `CV016`. Nothing reads the old names: rename them.
- **Getting started.** `atoo init` makes a working folder with
  starter house conventions and a preset library (twenty channel
  presets and three bus presets, made on a real WING), and points
  `~/.atoo.config` at them. `atoo init --demo` also copies the
  Demo show there as a show of your own to edit, build and apply.
- **Build.** A model drafts the plan for a show from your input list
  and your house conventions. Code with no model in it checks every
  value against the desk's real limits, and every choice your files did
  not state is announced as an INFO finding. A clean build is quiet: the
  findings split into the choices it made and the build details behind
  them. Channels and busses take presets from your library, an FX bus
  its effect from a bus preset, and an instrument named without its
  kind takes the most common one's preset, said in the notes.
- **Apply.** A preview by default; one explicit arm writes. In the
  browser it is four steps: what will be written, a preview that draws
  the desk as scribble strips with every change outlined, arm and
  write, and the history of writes. Every write is read back from the
  desk, anything that did not land is named, and `undo` reverses one
  run. Long reads and writes say what they are doing as they go. Desk
  reads keep several requests in flight; how much faster that is on a
  real desk has not been measured yet. Patch and amend change only what
  they say, for the setup window; patch finds the show's preset library
  itself.
- **Watch.** A read-only check of the desk on a loop, during the show,
  against your own watch conditions and, with the show's plan, against
  the plan: a route, a mute or an FX bus's effect that has drifted from
  it.
- **In the browser or the terminal.** `atoo ui` for Build, Apply
  and Watch, and every step as a command. A packaged Demo show runs
  with no desk: its Apply previews against a simulated WING, and its
  Watch sees faults come and go.
- **Consoles:** WING Compact, WING and WING Rack. A full apply resets
  the desk to its initialized state first on the Compact and the
  full-size WING; there is no initialized capture of a Rack yet.
