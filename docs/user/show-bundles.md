# Show bundles

One directory per show. Every command then takes `--show DIR` instead of four or five file flags you have to remember to pass together and keep in sync by hand.

A bundle is a directory with **fixed filenames inside it and no manifest** — nothing to author, nothing to keep current. The names are the convention.

## The four slots

The [Demo show](demo.md) is one, and it ships with Atoo. From the top of an Atoo checkout:

```bash
ls starter/demo-show/
```

```
input.csv
instructions.md
plan.json
watch.json
```

A show you build also grows the folders in the second half of the table below (`journals/`, `builds/` and so on) as you use it.

| filename | what it is | who writes it |
|---|---|---|
| `input.csv` | the input list — one row per physical input | you |
| `instructions.md` | how *this* show works: a layer over your conventions | you |
| `plan.json` | the plan the last build made | `atoo build`, and nothing else |
| `plan.partial.json` | the part of the reply a FAILED build received, kept as evidence of why; removed by the next build that succeeds | `atoo build` |
| `plan.previous.json` | the plan the last writer of `plan.json` replaced: a rebuild, a Save in Build's step 04, **Keep this in the show**, or `atoo presets --expand`. A rebuild moves it aside the moment it asks the model, so a build that fails or is stopped leaves no out-of-date `plan.json` for Apply to offer. A build that stops before asking the model (the input list or a sheet has a cell that cannot work, or no model is set up) moves nothing. Each writer says what it changed against it, strip by strip ([What a rebuild changed](pipeline.md#what-a-rebuild-changed)). **Back out** in step 04, or `atoo back-out --show DIR`, puts it back as `plan.json` ([Backing out](build-a-show.md#backing-out-the-last-change-to-the-plan)). One generation only; not tracked by git (`.gitignore`) | `atoo build`, a Save, Keep, `atoo presets --expand` |
| `watch.json` | your [watch conditions](watch-conditions.md) | `atoo build` drafts it, you edit it (in the browser: Watch's **Watch conditions**) |
| `busses.csv` | the bus sheet: one row per bus, Main and Matrix, saying what it is for, what feeds it and where it goes. Build's step 04 edits it and lays it onto the plan, and a build lays it on too: a filled cell wins over the conventions, and a Name of `OFF` takes that bus, Main or Matrix out | [`atoo capture`](capture.md), step 04's **New file** on a show with no plan yet, or the first Save in step 04's Busses table |
| `outputs.csv` | one row per output socket the desk patches: the socket, its source in the desk's own words (a split's input socket, or `Bus 9 L`), and notes. A build lays it on: a filled row wins over the conventions and over `busses.csv`, and `OFF` disconnects that socket. Two more rows, `Monitor 1` (the phones) and `Monitor 2` (the monitor speakers), say what each monitor listens to ([What the monitors listen to](capture.md#what-the-monitors-listen-to)) | [`atoo capture`](capture.md#every-output-socket-outputscsv), Build step 04's [Outputs table](capture.md#the-outputs-table) (**New file** there on a show with no plan yet), or by hand |
| `user.csv` | one row per USR slot the show uses: the slot, what it takes (a strip at its `PRE` or `POST` tap and leg for a user signal, an input socket for a user patch) and its name. A build lays it on: a filled row wins over the conventions for its slot, and `OFF` takes the slot out | [`atoo capture`](capture.md#user-signals-and-patches-usercsv), or Build step 04's User signals and patches table |
| `captures/` | a **directory**: the `.snap` (or a live desk's reading) a captured show was made from | [`atoo capture`](capture.md) |
| `journals/` | a **directory**: every journaled write in time order, one file each, named for the desk it wrote to — which `atoo undo` walks back one step at a time, per desk. The newest 5 are kept | `apply`, `patch`, `amend` and `undo`, on `--confirm` |
| `builds/` | a **directory**: one file per build — done, failed or stopped — holding what each model call noted and what it cost. The newest 5 are kept | `atoo build` (and the UI's Build) |
| `logs/` | a **directory**: text transcripts of a build and its verify, `<UTC time>-build.txt` and `<UTC time>-verify.txt`, one pair per run. The newest 5 runs are kept | a rebuild script of your own, if you keep one |
| `backups/` | a **directory**: the file a **Change file** copy replaced, as `<name>.bak` — one per file, the newest replacing the last | the UI's file picker |
| `previews/patch.json` | the change set the last `atoo patch` preview compiled, kept so a `--confirm` of the same change writes exactly it ([Patch](patch.md#write-exactly-the-change-you-reviewed)). Each preview replaces it; not tracked by git (`.gitignore`) | `atoo patch` |

**Only plan files and the files you write sit at the top level**: `input.csv`, `instructions.md`, `plan.json`, `watch.json`, and `plan.previous.json` / `plan.partial.json` while they exist. Everything else Atoo writes goes in one of its folders, and the two that grow with every run, `journals/` and `builds/`, are pruned to their newest **5** entries straight after each write. Atoo does not write `logs/`: a rebuild script of your own that saves its transcripts there can keep it to the newest 5 runs with `python3 -m atoo.prune logs DIR`, a run's build and verify transcripts kept or removed together.

The listing above is not a one-to-one match for that table, and neither is wrong: the Demo show has never been built, applied or had a file replaced from this copy, so it has no `builds/`, `journals/` or `backups/`.

The folders are not slots in the strict sense. `builds/` is covered in [the pipeline](pipeline.md); `plan.json` keeps only a pointer to its own build's file, at `meta.build_log_file`, and that file is never pruned while a plan points to it. See [the journal](journals.md) for what is inside `journals/`, and why undo reaches back at most 5 writes.

Each entry in `journals/` is named `<UTC time>-<kind>-<desk>.json`, for example `20260924T190104.102728Z-amend-S2203A1.json`: the time first, so the files sort in the order the desks received them; the kind (`apply`, `patch`, `amend` or `undo`); and the **serial number** of the desk it wrote to, as the desk states it. A desk that states no serial is named by the address it was reached at instead (`...-apply-198.51.100.7.json`, with `_port<N>` on the end only for a port other than 2223). Anything that is not a letter, digit or dot becomes `_`. The serial rather than the IP, because the IP changes when the desk moves from the home network to the gig network and the desk does not. See [One plan, two desks](two-desks.md#one-plan-two-desks).

`plan.json` has one writer: `build`, because it is made from the input list, the conventions and the instructions. A confirmed change or amend records what it put on a desk in that desk's entry under `journals/`, and the next change or amend of that desk reads it from there rather than from `plan.json` — which is also how a backup desk still gets channels the primary was changed with (see [Amending both desks](two-desks.md#amending-both-desks)). See [After a confirmed amend or change](amend.md#after-a-confirmed-amend-or-change-planjson-is-unchanged). For the rebuilt-plan route, build the rebuild to a different file (`--out my-show/rebuilt.plan.json`) rather than over `plan.json`: the amend needs both. On the command line that path is relative to where you run it, not to the bundle.

**A missing slot is an ordinary state, not an error.** There is no `plan.json` until the first build and no `journals/` until the first confirmed write, and a bundle in that state is a perfectly good bundle. Each command asks only for the slots it actually needs.

A snapshot is **not** a bundle slot: it is a capture of one moment rather than one of the show's standing artifacts, so `compare` always wants it named explicitly.

## What `--show` saves you

`verify` is the clearest case, because both of its file arguments are bundle slots — the plan and the input list both come from the directory:

```
atoo verify --show docs/user/demo/touringband
```

```
0 error(s), 0 warning(s), 1 info, 14 note(s)

  [info] plan.mute_groups[Speech]: mute group 'Speech' is declared but no channel or bus joins it -- it does nothing  (group.empty)

  [note] plan: 'Magenta' is the desk's Pink (11): EG 1. The desk has no color called 'Magenta'; Atoo used that name for 11 until the desk was asked, so it still resolves. Say 'Pink' to use the desk's own word  (strip.colour-alias)
  [note] busses[MON5, MON6, Drums, Drums Comp, Vocals, Keys, Horns, VOX Reverb, VOX Delay, Snare Verb, INST Reverb] (11 busses): width set to stereo -- the conventions did not state it; decided by the generator: Instructions add MON5 and MON6 as stereo IEM mixes, patched to AES50-A socket pairs / Mix busses conventionally stereo / FX busses conventionally stereo  (inferred.bus-width)
  [note] outputs[Matrix 1]: Matrix index set to 1 -- the plan left it out; decided by Atoo's fallback rule: its name, 'Matrix 1', states slot 1  (inferred.output-index)
  [note] channels[Keys L]: linked as a stereo pair -- no convention states it; decided by the generator: Input list designates Keys L/R as left/right pair on consecutive AES50-A sockets 15+16; stereo pairing conventional for DI sources  (inferred.channel-stereo)

APPLICABLE: INFO to review, no warnings.
```

The transcripts on this page run from the top of an Atoo checkout, on `docs/user/demo/touringband`, a touring band's show frozen so that what is printed here stays true. On your own show it is `--show my-show`.

**Every command that reads a show's files takes `--show`:** `build`, `verify`, `compare`, `apply`, `patch`, `amend`, `undo`, `audit`, `watch`, `ui` and `lessons`. (`ping` needs only an address, and `presets` reads your preset library, not a show.)

**A show's name is enough, from any folder.** `--show touringband`, where there is no `touringband` folder, opens the one in your [working folder](configuration.md) (`~/Documents/Atoo/touringband` after `atoo init`) and names it on one line before anything else: *NOTE --show touringband: not a folder here, so the one in the working folder (~/Documents/Atoo): …*. A `touringband` folder where you are wins, and a path (anything with a `/` in it) is never looked up. `lessons` takes the folder as given.

`compare` takes the plan from the bundle and the snapshot from you:

```bash
atoo compare --show docs/user/demo/touringband \
                  --snapshot docs/user/demo/touringband/console-after-apply.snap
```

```
110 difference(s), 0 not compared

  [error] ch 1 (Kick): plan sends to 'MON5' at -144dB; the desk saved 0dB  (snapshot.send-level)
  [error] ch 1 (Kick): plan sends to 'MON5' pre-fader; the desk saved POST  (snapshot.send-mode)
  ...
  [error] ch 4 (Tom1): plan patches to A 3; the desk is on A 4  (snapshot.patch)
  ...
  [error] ch 9 (Keys L): plan names this 'Keys L'; the desk has 'Keys'  (snapshot.name)
  ...

Only fields the plan actually states are compared -- a null fader is not an assertion about where the fader should be.
```

Exit `2`. Those differences are real. The capture was saved from a desk running an earlier build of this show, and `plan.json` has since been rebuilt from an edited input list and `instructions.md`, so the two now disagree about sends, DCA membership, mutes, high-passes and one name. Three of the differences — Tom1, BassDI and EG 1 patched one socket off — go back to the capture itself. That is what makes it a usable example rather than a green screenshot.

`watch` picks up `watch.json`, which nothing on the command line named. Against the audit demo capture, `starter/audit-demo/` in the repository (`atoo init` copies it to `~/Documents/Atoo/audit-demo/`):

```bash
atoo watch --show docs/user/demo/touringband --state-sequence starter/audit-demo/audit_demo_state.json
```

```
Watching 1 state file(s) in sequence every 2s (Ctrl-C to stop) -- read-only, nothing here writes to a console.

[2026-10-03T07:22:45+00:00] baseline -- 12 finding(s) already present:
Audit findings: 8 warning, 3 info, 1 note.

... the 12 findings
```

Drop `--show` and the same command reports **11**. The bundle adds two from its own `watch.json`, which nothing on the command line named: its `Kick` condition fires (`CH 1 "Kick" is not muted`), and its `main-fader-floor` condition adds a note that it read `Main` as `MAIN 1`. Its plan adds one more, an info, `CV018`: the capture has BUS 1 "Drums" routed to Main 1, and the rebuilt plan's bus 1 is a monitor bus with no Main route. It also takes two away: with the bundle's plan, L002 is quiet about CH 7's fader at the floor, because the plan puts that fader there, and Watch no longer says it is watching without a plan (W005). See [Watch conditions](watch-conditions.md) for what those findings mean.

## An explicit flag always beats the bundle

`--show DIR --plan elsewhere.json` reads `elsewhere.json`. This is the same precedence a flag already has over a default in `~/.atoo.config`, and it is how you check one show's plan against another show's input list — usually by accident, and usually informatively:

```
atoo verify --show docs/user/demo/touringband --plan starter/demo-show/plan.json
```

```
31 error(s), 0 warning(s), 3 note(s)

  [error] channels[Rack Tom]: source 'Rack Tom' is not on the input list -- the plan invented an input that nobody is going to plug in  (reconcile.invented-source)
  ...
```

## Two files that do not go in the bundle

**Your conventions file stays outside it.** Conventions are your standing house style — how *you* set up a board, re-run against every show you ever do. A copy in every show directory would defeat the point, so the bundle has no slot for one and you name it each time with `--conventions`, or once in `~/.atoo.config`. See [Writing conventions](conventions.md).

**`instructions.md` is the opposite, and it does go in the bundle.** It is how *this one* show works — `touringband/instructions.md` adds two stereo IEM mixes, MON5 and MON6, and high-passes the vocals at 100Hz tonight rather than the house 120Hz. Both layers reach the model on a build, and the build says which wins — your house style is the default, anything the show restates replaces it **for this show only**, and where `instructions.md` is silent the conventions apply in full. Whenever there is more than one layer the build prints them in order, and records the same list in the plan itself at `meta.conventions_stack` — because a plan you cannot explain afterwards is worse than one you have to think about.

Neither file has to be made by hand first. In `atoo ui`, Build step 01's **New file** makes an empty house conventions file (and can name it in `~/.atoo.config` for you), step 02's **New file** makes an `input.csv` with its columns and no rows in the open bundle when it has none, and step 03's **New file** makes an empty `instructions.md` there. All refuse to overwrite anything. Each step edits its file as one text, and offers an **Example** beside the editor — a starting layout of headings and comments, with no rules — that reaches the file only if you insert it and Save. See [Build's first three steps](build-a-show.md).

**A file you already have is copied in, not pointed at.** In the UI, choosing an input list or an instructions file from outside the open bundle with a Build tile's **Change file** copies it into the bundle as its `input.csv` or `instructions.md`, and reports it: *"Copied ~/lists/band.csv into festival/input.csv -- the bundle now owns its copy; edits to the original won't reach it."* A bundle that already has one is asked first (replace it, keeping the old one as `backups/input.csv.bak`; keep the bundle's; or cancel), never overwritten silently. So **New show…** and then an input list from your downloads folder gives you a complete, self-contained bundle. The house conventions file is the exception, for the reason above: it is used where it is, never copied. See [the file browser](build-a-show.md#1-make-the-show).

**`watch.json` goes with the bundle the same way.** Watch's **Watch conditions** names the bundle's `watch.json`, and its **Change file** copies a watch-conditions file from outside into the bundle as `watch.json` — the same question before replacing one, the same `backups/watch.json.bak`, the same note in the Findings panel. **New file** makes an empty `watch.json` in the bundle when it has none, and **Save** writes the bundle's. With no bundle open, a file is used where it is. See [Watch conditions](watch-a-show.md#3-say-what-matters-tonight-watch-conditions).

That record says where each file is **relative to the bundle** — usually `../house-rules.md` — along with its absolute path and a fingerprint (sha256) of what it held. So when you open the bundle in the UI, step 01 shows the conventions file this show was built from, not whatever your config names today, and tells you if that file has been edited since, has moved, or is gone. Move the bundle and its house file together and it still finds it.

A build records the same fingerprint of `input.csv`, at `meta.input_list`. With all three recorded, the UI can say a plan is **stale** — `input.csv`, `instructions.md` or the house file has changed since it was built — and offer **Rebuild plan**; `atoo apply --show` and the Apply screen's pre-flight say so as a WARNING. All three files can be edited in the UI — see [Editing the three files](build-a-show.md).

## A build writes back into the bundle

Point `build` at the directory and the plan lands *in* it, rather than beside whatever `--out` happened to name:

```bash
atoo build --console-model wing-compact --show my-show --conventions conventions.md
```

The flag is for the first build. Once the show has a `plan.json`, `atoo build --show my-show` takes the model from it, with a NOTE.

After that the directory is one draggable thing holding the whole show. The build also leaves its own log in `builds/` — one file per build, kept even when the build fails or is stopped, the newest 5 at a time; see [the pipeline](pipeline.md).

A bundle build drafts `watch.json` too — a short list of things worth an alert if they move mid-show, written by a pass that reads the finished plan. Each drafted entry is marked `"source": "drafted"`, and **the file is yours**: edit it, delete from it, raise a severity. A later build **merges** rather than overwrites. It keeps a description you rewrote, and it does not restore a condition you deleted — a top-level `drafted` list records everything that has ever been proposed, which is what makes a deletion stick. Without it, a rule you removed on purpose would look exactly like one that was never drafted.

**A build does not add a rule you already have**, however the draft spells it. Two conditions are the same when they cover the same strips (a name is looked up in the plan, so `MAIN PA` and `MAIN 1` are one strip, and a `DCA 1-5` covers `DCA Vocals`) and ask the same field, operator and value. The id, the wording and the severity do not matter. The build says which drafted condition it left out and which of yours already says the same. A different threshold on the same strip is not the same rule: it is added, and the build notes that the two overlap.

Two things a watch-conditions draft will not do: fail your build (a plan that built and a draft that did not is a warning, not an error), and write anything it cannot validate. Each drafted condition is checked on its own: a key a condition does not have is dropped, a condition naming a field outside the vocabulary is left out, each with a `NOTE watch-conditions draft:` line saying which, and the rest are kept. A draft with nothing usable in it writes nothing, and leaves any existing `watch.json` as it was.

`apply --confirm` writes back too — a new, timestamped entry in `journals/`, which it never overwrites. The newest 5 entries are kept, so undo reaches back at most 5 writes ([the journal stack](journals.md#the-stack)); copy one aside if a particular run must outlive that.

**Every file Atoo writes in a bundle is written whole.** `plan.json`, the sheets, `watch.json` and the journals are each written beside the old file and then put in its place, so a full disk or a crash part way leaves the file as it was, never half of it. A show always has its `plan.json`: the one being replaced is copied to `plan.previous.json` first, and the new one takes its place in one step.

## When a directory is not a bundle

Each command names the slot it could not find:

```
demo-show is not a usable show bundle: no 'plan.json' in it. A bundle is a directory with fixed filenames inside (input.csv, instructions.md, plan.json, watch.json) -- see docs/user/show-bundles.md.
```

The mistake this guards against is laying a bundle out by hand and naming the input list after the show. The filenames are not suggestions.

`--input`, `--plan` and the rest work without a bundle too. A bundle is an extra way to invoke, not a replacement.

## See also

- [The command line](quickstart.md) — the whole path, once, on `touringband`
- [Writing an input list](input-lists.md) — what goes in `input.csv`
- [Writing conventions](conventions.md) — the file that stays outside the bundle
- [The journal](journals.md) — what `apply --confirm` writes into `journals/`
- [Watch conditions](watch-conditions.md) — what `watch.json` is for
- [Command reference](cli-reference.md) — every flag, generated from the code
