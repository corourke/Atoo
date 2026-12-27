(() => {
  "use strict";

  // Build step 04, Plan (version H) -- loaded by the
  // shell (`/`) after shell.js, and coded against `window.Atoo`.
  //
  // Two halves. The first is the plan RENDERER that was the read-only
  // viewer at `/setup` (FR-6.3): it ports the grouping and labeling
  // *ideas* from atoo/render.py's private helpers into JS (that file
  // is prose for `atoo build --pretty` and is not imported here).
  // `/setup` retired when step 04 landed; its renderers did not, and this
  // is still the only thing that draws a plan -- since 2026-09-26 as
  // version H's combined Input+Plan table, whose Input cells are step
  // 02's own editor (`SP.inputEditor`), not a copy of it.
  //
  // The second half runs the build: `POST /api/build/run` starts
  // `atoo build --show DIR` in a worker thread on the server, and
  // `GET /api/build/status` says running / done / failed with the
  // build's own output, so a long build reads as working rather than
  // hung -- and its `progress`, the model call the build is in, drawn as
  // a live readout (renderProgress), with what the model is writing read
  // out of its partial JSON (renderLive). Stop (`POST /api/build/stop`)
  // ends the build and its model call; the run then reads Stopped, with
  // the server's checked sentence about what was written (nothing, unless
  // the stop came after the plan landed). The plan it writes is drawn here and its verify and critic
  // findings go to the shared dock, each with a jump link back to the
  // section and the plan object that caused it -- and only there: this step draws one line counting them (`paintFindingsSummary`).
  // A Build refused for a missing input list or house file puts that
  // ERROR in the dock too (`publishRefusal`).
  //
  // Nothing here writes to a console. The only write is the build's own,
  // to the bundle's plan.json (and the watchlist it drafts), exactly as
  // the same command does from a terminal.

  const el = (id) => document.getElementById(id);
  // The shell's contract, for the renderer's editable Input cells (step
  // 02's editor, `inputEditor`); null only if shell.js did not load.
  const SP_ = window.Atoo || null;
  // Markup is built as elements: `h(tag, attrs, ...children)`.
  const h = SP_.h;
  const frag = SP_.frag;

  // ---- Descriptive helpers -- same grouping/labeling ideas as
  // render.py's _source_desc/_processing_desc/_bus_send_desc/_socket_desc/
  // _patch_desc/_destination_desc/_fed_by_desc, ported to JS rather than
  // imported (render.py is plain-text-for-a-terminal output, not a data
  // API, and this issue's scope says not to edit it).

  function sourceDesc(source) {
    if (!source) return "-";
    const bits = [source.type];
    if (source.model) bits.push(source.model);
    let desc = bits.join("/");
    const tags = [];
    if (source.stereo) tags.push("stereo");
    if (source.phantom) tags.push("phantom");
    if (tags.length) desc += ` (${tags.join(", ")})`;
    return desc;
  }

  function eqDesc(eq) {
    // Band ids are the console's own ("low", "1".."6",
    // "high"), so nothing here has to know that a channel stops at 4 and a
    // bus runs to 6 -- it renders what the plan states, and the schema and
    // verifier are what refuse a band the strip does not have.
    if (!eq) return "";
    const bands = [];
    for (const band of eq.bands || []) {
      const parts = [];
      if (band.freq_hz != null) parts.push(`${band.freq_hz}Hz`);
      if (band.gain_db != null) parts.push(`${band.gain_db > 0 ? "+" : ""}${band.gain_db}dB`);
      if (band.q != null) parts.push(`Q${band.q}`);
      if (band.shape) parts.push(band.shape);
      bands.push(parts.length ? `${band.band} ${parts.join(" ")}` : `${band.band} (empty)`);
    }
    if (eq.model) bands.push(eq.model);
    if (eq.mix_pct != null) bands.push(`mix ${eq.mix_pct}%`);
    if (!bands.length) return eq.on != null ? `EQ ${eq.on ? "on" : "off"}` : "";
    return `${eq.on === false ? "EQ (off)" : "EQ"} [${bands.join("; ")}]`;
  }

  // A plan carries a named preset's values
  // (`processing.preset_values`, resolved by build) or only its name. The
  // count says which -- a name with no values writes nothing. An older
  // plan has no `preset_values` key at all, which reads as the latter.
  function presetCount(processing) {
    const values = processing && processing.preset_values;
    const leaves = values && values.leaves;
    if (leaves && typeof leaves === "object") {
      return ` (${Object.keys(leaves).length} values)`;
    }
    return " (not expanded \u2014 nothing written)";
  }

  function processingDesc(processing) {
    if (!processing) return "-";
    const bits = [];
    if (processing.hpf_hz != null) bits.push(`HPF ${processing.hpf_hz}Hz`);
    // The fields, phase 1 and then phase 2a. The phase 1 six had
    // been representable, writable and rendered by render.py
    // while this function still showed only two of them -- a page that
    // silently omits a stated value is the same class of failure as one
    // that silently blanks a renamed one.
    if (processing.hi_cut_hz != null) bits.push(`Hi-cut ${processing.hi_cut_hz}Hz`);
    if (processing.tilt_db != null) bits.push(`Tilt ${processing.tilt_db}dB`);
    if (processing.trim_db != null) bits.push(`Trim ${processing.trim_db}dB`);
    if (processing.balance_db != null) bits.push(`Balance ${processing.balance_db}dB`);
    if (processing.invert) bits.push("Inverted");
    if (processing.gain_db != null) bits.push(`Gain ${processing.gain_db}dB`);
    if (processing.preset) bits.push(`preset "${processing.preset}"${presetCount(processing)}`);
    const eq = eqDesc(processing.eq);
    if (eq) bits.push(eq);
    // The channel's second EQ (`ch.{n}.peq`, the PreSend EQ) -- same band
    // shape, different tap point, so it is labelled rather than merged.
    const peq = eqDesc(processing.presend_eq);
    if (peq) bits.push(peq.replace("EQ", "PreSend EQ"));
    return bits.length ? bits.join(", ") : "-";
  }

  function faderDesc(fader) {
    if (!fader) return "-";
    const bits = [];
    if (fader.fader_db != null) bits.push(`${fader.fader_db}dB`);
    if (fader.muted) bits.push("muted");
    return bits.length ? bits.join(", ") : "-";
  }

  function busSendDesc(send) {
    const mode = send.mode || "mode?";
    const level = send.level_db != null ? `${send.level_db}dB` : "level?";
    return `${send.bus} (${mode}, ${level})`;
  }

  function socketDesc(socket) {
    if (!socket) return "patch?";
    return `${socket.group} ${(socket.sockets || []).join("-")}`;
  }

  // An input-list row's patch cell. The server names it `patch` whatever
  // the file's header says.
  function patchOf(values) {
    if (!values) return "";
    return values.patch != null ? values.patch : "";
  }

  function patchDesc(patch) {
    if (!patch) return "-";
    const desc = socketDesc({ group: patch.group, sockets: patch.sockets });
    return patch.stated ? desc : `${desc} (auto)`;
  }

  // A note's source in brackets, except the model's own -- most notes
  // are the model's, and step 04 is reading its plan.
  function noteLine(note) {
    if (note && typeof note === "object" && note.source && note.source !== "model") {
      return `[${note.source}] ${note.text || ""}`;
    }
    if (note && typeof note === "object") return note.text || "";
    return String(note);
  }

  // ---- Provenance (FR-6.3's acceptance criterion: a finding traces back
  // to the specific convention that produced it -- shown per field,
  // exactly as compile_plan()/generate.py already computed it, never
  // re-derived here).

  const PROVENANCE_LABELS = {
    channel: "Channel", patch: "Patch", processing: "Processing", dca: "DCA",
    mute_group: "Mute group", bus_sends: "Bus sends", fader: "Fader",
  };

  // ---- Channels / busses / outputs, as tables (version H) ---------
  //
  // Per version H, the step for Plan output
  // is tabular, with a disclosure for more detail instead of cards. So
  // channels are H's combined Input+Plan table -- one row per input,
  // Input columns (collapsed to Socket + Name by default) beside the
  // plan's Ch #, DCAs and Mute Groups -- and every row has a disclosure
  // for the rest: HPF, preset, fader, colour, sends, where the name is
  // actually written, provenance. Busses and outputs are two compact
  // tables of the same kind below it (H draws channels only; the
  // rest was decided 2026-09-26).
  //
  // Nothing the cards printed is lost: the card's header and every
  // `<dt>` it drew is a column or a detail line here.

  // Every row a finding can be about carries what it is and its name, and
  // an id built from both, so a finding in the dock can jump to it.
  // `data-step="plan"` is what makes the shell's jump open step 04 first;
  // the jump then opens the row's disclosure (`atoo:jump`, below).
  function cardId(kind, name) {
    return "plan-" + kind + "-" + String(name == null ? "" : name)
      .toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  }

  // A stereo channel (stereo channels are
  // visible): the source is linked as a pair, which is what apply writes
  // (`source.stereo` -> the socket's mode "ST"), or the plan patches it
  // to two sockets. Either says two input rows are one strip.
  function isStereo(ch) {
    return !!((ch.source && ch.source.stereo) || (ch.patch && (ch.patch.sockets || []).length > 1));
  }


  // Everything the processing block states beyond HPF and preset, which
  // have lines of their own -- the same words processingDesc gives.
  function processingRest(processing) {
    if (!processing) return "-";
    return processingDesc(Object.assign({}, processing, { hpf_hz: null, preset: null }));
  }

  // ---- Elements for the plan's tables -------------------------
  //
  // Every table on this step is built as elements (`window.Atoo.h`): a value
  // is only ever a text node or an attribute value.

  const dashEl = () => h("span", { class: "setup-dim" }, "—");

  function kvEl(pairs, cls) {
    const rows = pairs.filter((p) => p);
    return rows.length
      ? h("dl", { class: cls || "setup-kv" }, rows.map(([dt, dd]) => [h("dt", null, dt), h("dd", null, dd)]))
      : null;
  }

  function listOrDashEl(list) {
    return list && list.length ? list.join(", ") : dashEl();
  }

  function provenanceEl(prov) {
    if (prov == null) return null;
    if (typeof prov === "string") {
      return prov ? h("details", { class: "setup-provenance" }, h("summary", null, "Provenance"),
        h("p", { class: "setup-provenance-line" }, prov)) : null;
    }
    const keys = Object.keys(prov);
    if (!keys.length) return null;
    return h("details", { class: "setup-provenance" }, h("summary", null, "Provenance"),
      h("dl", { class: "setup-kv" }, keys.map((k) => [h("dt", null, PROVENANCE_LABELS[k] || k),
        h("dd", null, prov[k])])));
  }

  function rowEl(kind, name, cls, attrs, ...cells) {
    const id = cardId(kind, name);
    return h("tr", Object.assign({
      class: "row-primary" + (cls ? " " + cls : "") + changeRowClass(id), id: id,
      "data-step": "plan", "data-kind": kind, "data-name": name,
    }, attrs || {}), cells);
  }

  function expandCellEl(kind, name) {
    const id = cardId(kind, name);
    return h("td", { class: "col-expand" },
      h("button", { type: "button", class: "row-expand-btn", "aria-expanded": "false",
                    "aria-controls": id + "-detail", "aria-label": `${name} — show details` },
        h("span", { class: "chevron", "aria-hidden": "true" }, "▸")));
  }

  function stBadgeEl(ch, partner) {
    const title = partner
      ? `The second input of ${ch.name}: the same stereo channel as the row above`
      : `Stereo channel: this row and the next are one stereo strip, ${ch.name}`;
    return h("span", { class: "prop ct-st", title: title }, partner ? "↳ ST" : "ST");
  }

  function noteButtonEl(row, extraCls) {
    const text = (row.values && row.values.notes) || "";
    const has = String(text).trim() !== "";
    return h("button", {
      type: "button",
      class: `btn-icon note-btn${has ? " has-note" : ""}${extraCls ? " " + extraCls : ""}`,
      "data-note-key": row.key, title: has ? text : "Add a note",
      "aria-label": has ? "Edit note: " + text : "Add a note",
    }, SP_ && SP_.noteIconNode ? SP_.noteIconNode(text) : null);
  }

  const findingsCellEl = (id) => h("td", { class: "col-findings", "data-findings-for": id });

  function detailRowEl(kind, name, colspan, ...inner) {
    return h("tr", { class: "row-detail", id: cardId(kind, name) + "-detail", hidden: true },
      h("td", { colspan: colspan }, h("div", { class: "row-detail-inner" }, inner)));
  }

  function colourEl(colour) {
    if (!colour) return dashEl();
    if (colour.index == null) {
      return frag(h("span", { class: "colour-chip colour-unknown" }), colour.stated, " ",
        h("span", { class: "setup-dim" }, "— not a desk color; not written"));
    }
    const name = colour.name || colour.stated || "";
    return frag(h("span", { class: "colour-chip", "data-colour": String(name).toLowerCase() }),
      name, " ", h("span", { class: "readout" }, `col ${colour.index}`));
  }

  // The desk number that heads a row -- "3", "Aux 3", "B3", "M1", "MX1",
  // always as the server labelled it (`channel_display.label`,
  // `bus_display.label`, `output_display.label`), never worked out here.
  // Painted the color the plan will set when it states one the desk has;
  // neutral otherwise, and the tooltip says which. `sub` is a stereo pair's
  // second socket: the same strip, drawn quieter.
  function numChipEl(label, colour, noColourNote, sub) {
    if (label == null || label === "") return dashEl();
    let title;
    let named = null;
    if (colour && colour.index != null && colour.name) {
      named = String(colour.name).toLowerCase();
      title = `Color: ${colour.name} (col ${colour.index})`;
    } else if (colour && colour.stated) {
      title = `Color: ${colour.stated} is not a desk color; not written`;
    } else {
      title = noColourNote || "Color: none in the plan";
    }
    if (sub) title += " — the second socket of this stereo pair";
    return h("span", { class: "ch-num num-chip" + (sub ? " num-chip-sub" : ""), "data-colour": named,
                       title: title }, label);
  }

  function changeChipEl(id) {
    const strip = changeMarks[id];
    if (!strip) return null;
    const unasked = strip.severity === "WARNING";
    const kind = String(strip.kind || "changed");
    return h("span", { class: `state chg-state${unasked ? " is-warn" : ""}`,
      title: (unasked ? "Not asked for: " : "Since the last build: ") + (strip.summary || kind) +
        (strip.reason ? " -- " + strip.reason : "") }, kind.charAt(0).toUpperCase() + kind.slice(1));
  }

  function writtenToEl(ch, home) {
    if (!home) return dashEl();
    const codes = [];
    (home.addresses || []).forEach((a, i) => { if (i) codes.push(" and "); codes.push(h("code", null, a)); });
    const strip = (ch.bank === "aux" ? "aux " : "strip ") + ch.channel;
    if (home.linked) {
      return frag(codes, ` — the socket, not the strip; ${strip} inherits it (`, h("code", null, "clink"),
        ' = 1, "Link Customization to Source")');
    }
    return frag(codes, " — the strip itself (", h("code", null, "clink"), ` = 0: ${home.why || ""})`,
      home.shared_with && home.shared_with.length > 1
        ? `; the socket is labeled for all of ${home.shared_with.join(", ")}` : null);
  }

  function sendsEl(ch) {
    const bits = (ch.bus_sends || []).map(busSendDesc);
    return bits.length ? bits.join(", ") : dashEl();
  }

  function channelDetail(ch, display) {
    const p = ch.processing || {};
    const rest = processingRest(p);
    const mains = (ch.main_routes || []).map((r) => "Main " + r.index).join(", ");
    const nameLine = ch.color ? frag(ch.name, " ", h("span", { class: "setup-tag" }, `[${ch.color}]`)) : ch.name;
    return frag(
      kvEl([
        ["HPF", p.hpf_hz != null ? h("span", { class: "readout" }, `${p.hpf_hz} Hz`) : dashEl()],
        ["Preset", p.preset ? p.preset + presetCount(p) : dashEl()],
        rest !== "-" ? ["Processing", rest] : null,
        ["Fader", ch.fader ? h("span", { class: "readout" }, faderDesc(ch.fader)) : dashEl()],
        ["Color", colourEl(display.colour)],
        ["Sends", sendsEl(ch)],
        mains ? ["Direct route", mains] : null,
      ]),
      kvEl([
        ["Strip", frag(numChipEl(display.label, display.colour), " ", nameLine)],
        ["Source", sourceDesc(ch.source)],
        ["Patch", patchDesc(ch.patch)],
        // The alternate input, only when the plan states one
        // (a plan built before it has no `alt_patch` at all).
        ch.alt_patch ? ["Alternate", patchDesc(ch.alt_patch)] : null,
        ["Written to", writtenToEl(ch, display.name_home)],
      ]),
      provenanceEl(ch.provenance));
  }

  // The row's note, in the disclosure: the same icon and popup as the
  // table cell (and step 02's), with the note written out beside it.
  function notesDesc(row, editable) {
    const text = (row.values && row.values.notes) || "";
    const shown = String(text).trim() ? h("span", { class: "ct-note-text" }, text) : dashEl();
    return editable ? frag(noteButtonEl(row, "ct-note-detail"), " ", shown) : shown;
  }

  // ---- the join: one row per input -------------------------------------
  //
  // A plan channel names the input-list row it came from (`source.input`)
  // and the socket(s) it is patched to; a row is joined by that name
  // first, then by patch (`patch_key`, parsed on the server, as
  // `channel_display.patch_keys` is -- `socket_key`/`socket_keys`, still read). A stereo channel's second socket
  // is a row of its own; an input the plan does not place is a row with
  // empty Plan cells; a channel no row feeds is a row with empty Input
  // cells. Joined on the row's ORIGINAL name, so renaming it here does
  // not unhook it mid-edit.

  function joinRows(plan, display, inputs) {
    const used = {};
    const free = (r) => !used[r.key];
    const out = [];
    (plan.channels || []).forEach((ch, i) => {
      const d = display[i] || {};
      const keys = d.patch_keys || d.socket_keys || [];
      const wanted = ch.source && ch.source.input;
      let row = inputs.filter((r) => free(r) && wanted && r.original.name === wanted)[0]
        || inputs.filter((r) => free(r) && r.patchKey && r.patchKey === keys[0])[0]
        || null;
      let sharesWith = null;
      if (row) used[row.key] = true;
      else {
        const other = inputs.filter((r) => r.patchKey && keys.indexOf(r.patchKey) !== -1)[0];
        if (other) sharesWith = other;
      }
      out.push({ type: "channel", ch: ch, d: d, input: row, sharesWith: sharesWith });
      // The pair's second row: by the socket the input list states for
      // it, else by name (`source.pair_input`) -- a pair whose rows state
      // no socket, the sockets counted by the build.
      const pairName = ch.source && ch.source.pair_input;
      keys.slice(1).forEach((key, n) => {
        const pair = inputs.filter((r) => free(r) && r.patchKey && r.patchKey === key)[0]
          || inputs.filter((r) => free(r) && pairName && r.original.name === pairName)[0];
        if (pair) {
          used[pair.key] = true;
          out.push({ type: "pair", ch: ch, d: d, input: pair, socket: (d.sockets || [])[n + 1] || "" });
        }
      });
    });
    inputs.filter(free).forEach((r) => out.push({ type: "input", input: r }));
    return out;
  }

  // The rows step 04 edits: step 02's own, through the shell
  // (`inputEditor`), unsaved edits included -- or none, when the plan on
  // screen is not this bundle's (read-only, from the plan's own source).
  function editableInputs() {
    const editor = SP_ && SP_.inputEditor;
    if (!editor || !editor.available() || !planIsBundles()) return null;
    const sources = SP_.buildSources ? SP_.buildSources() : null;
    const records = (sources && sources.input_list && sources.input_list.records) || [];
    const keyByLine = {};
    records.forEach((r) => { keyByLine[r.line] = r.patch_key || r.socket_key || null; });
    return editor.rows().map((row) => Object.assign({}, row, {
      patchKey: row.line == null ? null : keyByLine[row.line] || null,
    }));
  }

  // ---- the Channels table: the input list's own columns ------------------
  //
  // One editable view (mockup revision 3; the maintainer: "Can we
  // just combine it into one, editable view?"): the sheet's columns, every one
  // editable through step 02's own cells. A blank cell is blank in the file;
  // its placeholder is what the plan has there -- what the conventions or
  // the last build put -- so nothing the plan does is hidden. The rest of
  // a row (model, preset, notes, and the plan's own detail) folds open.
  // The columns it draws: the server's (`input_list.TABLE_COLUMNS`, served
  // with the input list's source), so the table, step 02 and the file share
  // one definition of input.csv's columns.
  function sheetCols() {
    const sources = SP.buildSources ? SP.buildSources() : null;
    return (sources && sources.input_list && sources.input_list.table_columns) || [];
  }
  const SHEET_HEADS = { channel: "Channel", patch: "Patch", name: "Name", category: "Category",
    type: "Type", phantom: "48V", dca: "DCA", mute_group: "Mute group" };

  // What the plan has for a row's sheet cells, as the sheet would write them.
  function planCellValues(ch, d, pairIndex) {
    if (!ch) return {};
    const sockets = (d && d.sockets) || [];
    return {
      channel: ch.bank === "aux" ? `Aux ${ch.channel}` : String(ch.channel == null ? "" : ch.channel),
      patch: sockets[pairIndex || 0] || "",
      dca: (ch.dca || []).join("; "),
      mute_group: (ch.mute_group || []).join("; "),
    };
  }

  // The input socket's own colour on the desk, beside a Patch cell
  // (`outputs_sheet.display`): what a strip linked to it shows.
  function socketChipEl(text) {
    const s = outParseSocket(text);
    const colour = s ? ((outSheet.display || {}).sockets || {})[`${s.group} ${s.n}`] : null;
    return colour ? h("span", { class: "colour-chip sock-chip", "data-colour": colour,
      title: `${colour.charAt(0).toUpperCase() + colour.slice(1)}, the socket's own color on the desk` }) : null;
  }

  // `after` is a node for under the Name cell: the name the plan puts on the
  // strip when it is not the input's own, or why the row is not on a strip.
  function sheetCells(row, editable, planValues, after) {
    const v = row.values;
    const shown = planValues || {};
    const cells = sheetCols().map((col) => {
      const extra = col === "name" && after ? after : null;
      // `cell-input` only on a cell that holds an input: a text cell keeps
      // the table's own 8 by 12 padding.
      const cls = `${editable ? "cell-input " : ""}col-sheet-${col.replace("_", "-")}`;
      if (!editable && col === "phantom") {
        // The same neutral tag step 02 draws for 48V when it is read-only.
        return h("td", { class: cls },
          v.phantom ? h("span", { class: "prop", title: "Phantom power (48V) on" }, "48V") : null);
      }
      if (!editable) {
        const text = v[col] || "";
        const fallback = !text && shown[col]
          ? h("span", { class: "setup-dim ct-from-plan", title: "Blank in the input list: the plan's" }, shown[col])
          : dashEl();
        return h("td", { class: cls }, col === "patch" ? socketChipEl(text || shown.patch) : null,
          text || fallback, extra);
      }
      if (col === "phantom") {
        return h("td", { class: `${cls} col-phantom` },
          h("input", { type: "checkbox", "data-input-col": "phantom", "data-input-key": row.key,
                       "aria-label": "Phantom power (48V)", checked: !!v.phantom }));
      }
      const list = col === "type" ? "input-type-options" : (col === "category" ? "input-category-options" : null);
      return h("td", { class: cls }, col === "patch" ? socketChipEl(v.patch || shown.patch) : null,
        h("input", { type: "text", "data-input-col": col, "data-input-key": row.key, list: list,
                     placeholder: shown[col] || null,
                     title: shown[col] ? `Blank in the input list; the plan has ${shown[col]}` : null,
                     "aria-label": SHEET_HEADS[col], value: v[col] || "" }),
        extra);
    });
    cells.push(editable
      ? h("td", { class: "cell-input col-remove" },
          h("button", { type: "button", class: "btn-icon", "data-input-remove": row.key,
                        title: "Remove row", "aria-label": "Remove row" }, "✕"))
      : h("td", { class: "col-remove" }));
    return cells;
  }

  // A plan channel no input-list row feeds (a talkback strip the
  // instructions asked for): its cells as the plan has them, read-only.
  function planOnlyCells(ch, d, note) {
    const values = planCellValues(ch, d);
    const cell = (col, ...inner) => h("td", { class: `col-sheet-${col.replace("_", "-")}` }, inner);
    const on = !!(ch.source && ch.source.phantom);
    return [
      cell("channel", values.channel),
      cell("patch", values.patch
        ? [socketChipEl(values.patch), h("span", { class: "socket-chip" }, values.patch)] : dashEl()),
      cell("name", ch.name, " ", h("span", { class: "setup-dim", title: note }, "· no row")),
      cell("category", dashEl()), cell("type", (ch.source && ch.source.type) || ""),
      // The plan's 48V, as apply will write it (`channel.source.phantom`).
      cell("phantom", on
        ? h("span", { class: "prop", title: "Phantom power (48V) on: the plan sets it on this channel's socket" }, "48V")
        : h("span", { class: "setup-dim", title: "Phantom power off" }, "—")),
      cell("dca", listOrDashEl(ch.dca)), cell("mute-group", listOrDashEl(ch.mute_group)),
      h("td", { class: "col-remove" }),
    ];
  }

  // The input-list cells a row folds open: model, preset and notes.
  function inputDetail(row, editable) {
    if (!row) return null;
    const v = row.values;
    const field = (col, label) => [label, editable
      ? h("input", { type: "text", class: "detail-input", "data-input-col": col, "data-input-key": row.key,
                     list: col === "preset" ? "input-preset-options" : null, "aria-label": label,
                     value: v[col] || "" })
      : (v[col] || dashEl())];
    return kvEl([field("model", "Model"), field("preset", "Preset"), ["Notes", notesDesc(row, editable)]],
      "setup-kv sheet-kv");
  }

  const CHANNEL_COLS = 12;  // Ch, expand, the eight sheet columns, remove, Findings

  // `plan.unassigned_inputs` holds bare names in a plan built before
  // 2026-09-29, and `{input, quote, from}` since: the words that said to
  // leave the row off the desk. Both are read.
  function unassignedName(entry) {
    return entry && typeof entry === "object" ? (entry.input || "") : (entry || "");
  }

  function unassignedLine(entry) {
    const name = unassignedName(entry);
    return entry && typeof entry === "object" && entry.quote
      ? `${name} ("${entry.quote}")` : name;
  }

  function channelRows(plan, display, inputs, editable) {
    const unassigned = (plan.unassigned_inputs || []).map(unassignedName);
    const out = [];
    let alt = false;
    joinRows(plan, display, inputs).forEach((item) => {
      // A stereo pair's second row keeps its first row's shading: one
      // channel, one band.
      if (item.type !== "pair") alt = !alt;
      const altCls = alt ? "" : "alt";
      if (item.type === "channel") {
        const ch = item.ch;
        const row = item.input;
        // The name the plan puts on the desk, under the input's own name --
        // only when the two differ ("Keys L" -> "Keys L/R").
        const deskName = row && row.values.name !== ch.name
          ? h("span", { class: "meta ct-desk-name", title: "The strip's name in the plan -- what the " +
              "desk will show, not the input's own" }, `on desk: ${ch.name}`)
          : null;
        const stereo = isStereo(ch);
        // A plan built before its row was skipped still has the channel;
        // it is dimmed like the row, and verify says why
        // (`reconcile.skipped-source`).
        const rowSkipped = row && String(row.values.order || "").trim() === "-";
        const id = cardId("channel", ch.name);
        out.push(rowEl("channel", ch.name,
          altCls + (stereo ? " row-stereo" : "") + (rowSkipped ? " row-skipped" : ""),
          row ? { "data-input-key": row.key } : null,
          h("td", { class: "col-num" }, numChipEl(item.d.label, item.d.colour),
            stereo ? stBadgeEl(ch) : null, changeChipEl(id)),
          expandCellEl("channel", ch.name),
          row ? sheetCells(row, editable, planCellValues(ch, item.d, 0), deskName)
            : planOnlyCells(ch, item.d, item.sharesWith
              ? `${ch.name} has no input-list row of its own: it shares ` +
                `${patchOf(item.sharesWith.values) || "its patch"} with ${item.sharesWith.values.name}`
              : `${ch.name} has no input-list row: the plan made it (the instructions, or a row ` +
                "since renamed or removed)"),
          findingsCellEl(id)));
        out.push(detailRowEl("channel", ch.name, CHANNEL_COLS,
          inputDetail(row, editable), channelDetail(ch, item.d)));
      } else if (item.type === "pair") {
        const row = item.input;
        // The partner row: the same chip, drawn quieter, with "↳ ST" under
        // the first row's ST, and a bracket down the left of both rows
        // (`.row-stereo` / `.row-pair`) -- one channel on two input rows.
        out.push(h("tr", { class: `row-primary row-pair ${altCls}`, "data-input-key": row.key,
                           "data-pair-of": cardId("channel", item.ch.name),
                           title: `The second input of ${item.ch.name}'s stereo pair: the same strip` },
          h("td", { class: "col-num" }, numChipEl(item.d.label, item.d.colour, null, true),
            stBadgeEl(item.ch, true)),
          h("td", { class: "col-expand" }),
          sheetCells(row, editable, planCellValues(item.ch, item.d, 1), null),
          h("td", { class: "col-findings" })));
      } else {
        const row = item.input;
        const name = row.original.name || row.values.name;
        const onPurpose = unassigned.indexOf(name) !== -1;
        // `-` in the order column (FR-1.1): left out of the build on
        // purpose, from the input list itself.
        const skipped = String(row.values.order || "").trim() === "-";
        const mark = skipped
          ? h("span", { class: "ct-unassigned", title: "Skipped on the input list (- in its Order " +
              "cell): the next build leaves it out" }, "skipped")
          : onPurpose
          ? h("span", { class: "ct-unassigned", title: "The plan leaves this input off the desk on " +
              "purpose (plan.unassigned_inputs)" }, "unassigned")
          : h("span", { class: "setup-dim ct-unplanned-note", title: "Added or renamed since this plan " +
              "was built: Save places it when its Channel cell names a channel; otherwise rebuild" },
              "not in this plan");
        out.push(h("tr", { class: `row-primary row-unplanned${skipped ? " row-skipped" : ""} ${altCls}`,
                           "data-input-key": row.key },
          h("td", { class: "col-num" }, dashEl()),
          h("td", { class: "col-expand" }),
          sheetCells(row, editable, {}, mark),
          h("td", { class: "col-findings" })));
      }
    });
    return out;
  }

  // The plan's own source, when there is no editable input list to join:
  // a plan opened from elsewhere, or no bundle. Read-only.
  function inputsFromPlan(plan) {
    const rows = (plan.channels || []).map((ch, i) => {
      const s = ch.source || {};
      const values = { patch: "", name: s.input || ch.name, category: "", type: s.type || "",
                       model: s.model || "", phantom: !!s.phantom, notes: "", channel: "",
                       dca: "", mute_group: "" };
      return { key: "plan-" + i, line: null, values: values, original: { name: s.input || "" },
               patchKey: null };
    });
    // The inputs the plan leaves off the desk on purpose are rows too.
    (plan.unassigned_inputs || []).map(unassignedName).forEach((name, i) => {
      rows.push({ key: "plan-unassigned-" + i, line: null, patchKey: null, original: { name: name },
                  values: { patch: "", name: name, category: "", type: "", model: "",
                            phantom: false, notes: "", channel: "", dca: "", mute_group: "" } });
    });
    return rows;
  }

  const FINDINGS_TITLE = "This row's findings in the Findings panel: E errors, W warnings, I info, " +
    "N notes. Click a badge to find them there.";

  function channelTable(plan, display) {
    const inputs = editableInputs();
    const editable = !!inputs;
    return h("div", { class: "table-wrap ct-wrap" },
      h("table", { class: "ct ct-sheet", id: "plan-channels-table", "data-editable": editable ? "1" : "0" },
        h("thead", null, h("tr", null,
          h("th", { class: "col-num", title: "The channel the plan puts this input on, in the color it sets" }, "Ch"),
          h("th", { class: "col-expand" }, h("span", { class: "visually-hidden" }, "Expand")),
          sheetCols().map((col) => h("th", { class: `subhead-sheet col-sheet-${col.replace("_", "-")}` },
            SHEET_HEADS[col])),
          h("th", { class: "col-remove" }, h("span", { class: "visually-hidden" }, "Remove")),
          h("th", { class: "col-findings", title: FINDINGS_TITLE }, "Findings"))),
        h("tbody", { id: "plan-rows" }, channelRows(plan, display, inputs || inputsFromPlan(plan), editable))));
  }

  const findingsTh = () => h("th", { class: "col-findings", title: FINDINGS_TITLE }, "Findings");

  // A bus's bus preset, and the effect it loads -- the
  // engine build allocated, switched on whatever the preset was saved as.
  function busPresetDesc(b) {
    const v = b.preset_values;
    if (!v) return `${b.preset} (its values are not in the plan: nothing from it is written)`;
    return `${v.preset} (${v.file || "?"})`;
  }

  function busEffectDesc(b) {
    const inserts = (b.preset_values && b.preset_values.inserts) || [];
    return inserts.map((ins) => {
      const point = ins.point === "postins" ? "post-insert" : "pre-insert";
      if (ins.engine == null) return `${ins.model} -- no engine, not loaded`;
      return `${ins.model} on FX${ins.engine}, ${point}, switched on` +
        (ins.saved_on === false ? " (saved bypassed)" : "");
    }).join("; ");
  }

  // ---- the Busses and Mains and Matrix tables: the bus sheet -------------
  //
  // `busses.csv`, one row per bus, Main and Matrix. Both tables
  // edit the one file, so they share one editor (`busSheet`) and one Save.
  // A row shows the sheet's own columns; a blank cell's placeholder is what
  // the plan has (`derived`, `sheets.bus_rows_from_plan`), and the rest of
  // the row -- its sources and their tap, fx, preset, DCAs, mute groups,
  // label, notes, and the read-only Feeds -- folds open under it. Its
  // Outputs are read-only badges: outputs.csv says what feeds each socket,
  // and the Outputs table edits it (revision 3).
  //
  // The sheet's columns are the server's `columns`, from `sheets.BUS_COLUMNS`,
  // the one definition. What is here is only how the table
  // lays them out: the ones on the row, and the words a heading uses. Every
  // other column but `bus` (the row's own label) folds open under the row,
  // so a column the sheet gains shows without a change here.
  const BUS_ROW_COLS = ["name", "role", "width", "outputs"];
  const BUS_HEADS = { name: "Name", role: "Role", width: "Width", sources: "Sources", tap: "Tap",
    outputs: "Outputs", fx: "FX", preset: "Preset", dca: "DCA", mute_group: "Mute group",
    label: "Label", notes: "Notes" };

  function busHead(col) {
    return BUS_HEADS[col] || (col.charAt(0).toUpperCase() + col.slice(1).replace(/_/g, " "));
  }

  function busDetailCols() {
    return busSheet.columns.filter((col) => col !== "bus" && !BUS_ROW_COLS.includes(col));
  }
  const BUS_NOTE = "Save writes the busses.csv file and updates the build plan.";
  // Step 04 with no plan.json yet (the Desk sheets cards): there is no plan
  // to update, so Save writes the sheet and a build lays it on.
  const NO_PLAN_NOTE = "There is no plan yet, so Save writes the sheet only; a build lays it on.";
  function planless() { return !(current && current.plan); }
  const BUS_CAPACITY = 16;  // a WING's busses (`console_facts.CAPACITY`)

  // A row taken out by its Remove row button says OFF (a bus's Name, a
  // socket's or a slot's Source), the word each sheet already reads as "take
  // it out": Save takes the object out of the plan, with what pointed at it
  // said at INFO, and the line stays in the file so a rebuild leaves it out
  // too. The row stays on screen, dimmed; typing over OFF brings it back.
  const REMOVED = "OFF";
  function isRemoved(value) {
    return String(value || "").trim().toUpperCase() === REMOVED;
  }

  // The last cell of a sheet's row: its Remove row button, as the Channels
  // table has it, or an empty cell when the row cannot be removed (read-only,
  // or already removed).
  function removeCell(attr, value, show) {
    return show
      ? h("td", { class: "cell-input col-remove" },
          h("button", { type: "button", class: "btn-icon", [attr]: value, title: "Remove row",
                        "aria-label": "Remove row" }, "✕"))
      : h("td", { class: "col-remove" });
  }

  function removedTag(file, saved) {
    const why = saved
      ? `${file} says OFF: it is out of the plan, and a rebuild leaves it out too. Type over OFF to bring it back.`
      : "Save takes it out of the plan, with what points at it. Discard brings it back.";
    return [" ", h("span", { class: "state is-warn row-removed-tag", title: why }, "removed")];
  }

  const removeTh = () => h("th", { class: "col-remove" }, h("span", { class: "visually-hidden" }, "Remove"));
  const busSheet = {
    loaded: false, source: null, columns: [], derived: [], roles: { bus: [], output: [] }, rows: [],
    dirty: false, refusals: [], checking: null, note: "", noteKind: "", editable: false,
  };

  // `Bus 3`, `Main 1`, `Matrix 6` (or `Mtx 6`, `MX6`): the row's object.
  function busLabel(text) {
    const m = /^\s*(bus|main|matrix|mtx|mx)\s*(\d+)?\s*$/i.exec(String(text || ""));
    if (!m) return String(text || "").trim();
    const kind = { bus: "Bus", main: "Main", matrix: "Matrix", mtx: "Matrix", mx: "Matrix" }[m[1].toLowerCase()];
    return m[2] ? `${kind} ${Number(m[2])}` : kind;
  }

  function busKindOf(label) {
    return /^Bus\b/.test(label) ? "bus" : (/^(Main|Matrix)\b/.test(label) ? "output" : "bus");
  }

  // The sheet as the server read it, and a row for every plan object it has
  // no row for (blank, so its cells show the plan's values).
  function loadBusSheetPayload(data) {
    busSheet.loaded = true;
    busSheet.source = data.bus_sheet || null;
    busSheet.columns = data.columns || (busSheet.source && busSheet.source.columns) || [];
    busSheet.derived = data.derived || [];
    busSheet.roles = data.roles || { bus: [], output: [] };
    busSheet.rows = ((busSheet.source && busSheet.source.records) || []).map((r) => ({
      label: busLabel(r.values.bus), line: r.line,
      values: Object.assign({}, r.values), original: Object.assign({}, r.values),
    }));
    busSheet.derived.forEach((d) => {
      if (!busSheet.rows.some((r) => r.label === d.bus)) {
        busSheet.rows.push({ label: d.bus, line: null, values: { bus: d.bus }, original: { bus: d.bus } });
      }
    });
    busSheet.dirty = false;
    busSheet.refusals = [];
    // The sheet says something this plan has not taken in (a rebuild, or an
    // edit in a spreadsheet): Save lays it on, with nothing typed here.
    busSheet.behind = !!data.plan_behind;
  }

  function busRow(label) {
    return busSheet.rows.find((r) => r.label === label) || null;
  }

  function derivedRow(label) {
    return busSheet.derived.find((d) => d.bus === label) || null;
  }

  function busCellEdited(row, col) {
    return (row.values[col] || "") !== (row.original[col] || "");
  }

  function busRefusals(label, col) {
    return busSheet.refusals.filter((r) => r.sheet === "busses.csv" && r.row === label &&
      (col === undefined || r.column === col));
  }

  function busCell(row, col, derived, editable) {
    const value = row.values[col] || "";
    const shown = derived ? (col === "name" ? (derived.name || derived.key) : derived[col]) || "" : "";
    const marks = (busCellEdited(row, col) ? " is-edited" : "") +
      (busRefusals(row.label, col).length ? " is-refused" : "");
    const attrs = { "data-bus-row": row.label, "data-bus-col": col,
                    "aria-label": `${row.label} ${busHead(col)}` };
    if (col === "outputs") return busOutputBadges(row.label, derived);
    if (!editable) {
      return value ? value
        : (shown ? h("span", { class: "setup-dim ct-from-plan", title: "Blank in busses.csv: the plan's" }, shown)
          : dashEl());
    }
    if (col === "role" || col === "width" || col === "tap") {
      const choices = col === "role" ? (busKindOf(row.label) === "bus" ? busSheet.roles.bus : busSheet.roles.output)
        : (col === "width" ? ["mono", "stereo"] : ["pre", "post"]);
      const options = choices.slice();
      if (value && options.indexOf(value) === -1) options.push(value);
      return h("select", Object.assign({ class: `cell-select${marks}` }, attrs),
        h("option", { value: "", selected: !value }, shown ? `(${shown})` : "—"),
        options.map((o) => h("option", { value: o, selected: o === value }, o)));
    }
    return h("input", Object.assign({ type: "text", class: `cell-text${col === "sources" ? " cell-wide" : ""}${marks}` },
      attrs, { placeholder: shown || null, value: value,
               title: value || (shown ? "Blank in busses.csv; the plan has " + shown : "") }));
  }

  // Where a row goes, worked out from the other rows' sources (spec §1:
  // "Where it goes is shown, not stored").
  function busFeeds(label, key) {
    const names = [label.toLowerCase(), String(key || "").toLowerCase()];
    return busSheet.rows.filter((r) => r.label !== label).filter((r) => {
      const d = derivedRow(r.label) || {};
      const text = r.values.sources || d.sources || "";
      return text.split(";").some((part) => {
        const name = part.replace(/\((pre|post|group)\)\s*$/i, "").trim().toLowerCase();
        return name && names.indexOf(name) !== -1;
      });
    }).map((r) => {
      const d = derivedRow(r.label);
      const name = r.values.name || (d && (d.name || d.key)) || "";
      return name && name !== r.label ? `${r.label} ${name}` : r.label;
    });
  }

  function busDetail(row, derived, entry, editable) {
    const fields = busDetailCols().map((col) => {
      const head = busHead(col);
      if (col === "dca" && busKindOf(row.label) !== "bus") return null;
      if (col === "sources" || col === "tap") return [head, busCell(row, col, derived, editable)];
      const shown = derived && derived[col] ? derived[col] : "";
      const value = row.values[col] || "";
      return [head, editable
        ? h("input", { type: "text", class: `detail-input${busCellEdited(row, col) ? " is-edited" : ""}`,
                       "data-bus-row": row.label, "data-bus-col": col, "aria-label": `${row.label} ${head}`,
                       placeholder: shown || null, value: value })
        : (value || shown || dashEl())];
    });
    const feeds = busFeeds(row.label, derived && derived.key);
    fields.push(["Feeds", [feeds.length ? feeds.join(", ") : dashEl(), " ",
      h("span", { class: "setup-dim" }, "worked out from the other rows' sources; edit those to change it")]]);
    const sheet = kvEl(fields, "setup-kv sheet-kv");
    if (!entry) return sheet;
    return frag(sheet, kvEl([
      entry.fader ? ["Fader", h("span", { class: "readout" }, faderDesc(entry.fader))] : null,
      entry.processing ? ["Processing", processingDesc(entry.processing)] : null,
      entry.preset ? ["Bus preset", busPresetDesc(entry)] : null,
      busEffectDesc(entry) ? ["Effect", busEffectDesc(entry)] : null,
    ]), provenanceEl(entry.provenance));
  }

  const BUS_COLS = 10;  // #, expand, the row's sheet columns, remove, Findings (and room to spare)

  // One table's rows: every plan object of `kind` ("bus" / "output"), in the
  // plan's order, then any sheet row the plan does not have yet.
  function busSheetRows(kind, entries, display, cardKind) {
    const editable = busSheet.editable;
    const drawn = {};
    const out = [];
    let i = 0;
    const draw = (label, key, entry, derived) => {
      const row = busRow(label) || { label: label, line: null, values: { bus: label }, original: { bus: label } };
      drawn[label] = true;
      const bd = (display && key != null && display[key]) || {};
      const name = key != null ? key : label;
      const id = cardId(cardKind, name);
      const removed = isRemoved(row.values.name);
      out.push(rowEl(cardKind, name, (i % 2 ? "alt" : "") +
        (busRefusals(label).length ? " row-refused" : "") + (removed ? " row-removed" : ""),
        { "data-bus-label": label },
        h("td", { class: "col-num" }, numChipEl(bd.label || label.replace(/^Bus /, "B").replace(/^Main /, "M")
          .replace(/^Matrix /, "MX"), bd.colour, cardKind === "output"
          ? "Color: none stated — Apply leaves the desk's" : null),
          key != null ? changeChipEl(id) : null),
        expandCellEl(cardKind, name),
        BUS_ROW_COLS.map((col) => h("td", { class: `${editable && col !== "outputs" ? "cell-input " : ""}col-bus-${col}` },
          busCell(row, col, derived, editable),
          col === "name" && removed ? removedTag("busses.csv", !busCellEdited(row, "name")) : null,
          col === "name" && !entry && !removed && !planless()
            ? [" ", h("span", { class: "setup-dim ct-unplanned-note" }, "not in this plan: Save adds it")] : null)),
        removeCell("data-bus-remove", label, editable && !removed), findingsCellEl(id)));
      busRefusals(label).forEach((r) => {
        out.push(h("tr", { class: "row-refusal", "data-refusal-for": label }, h("td", { colspan: 2 }),
          h("td", { colspan: BUS_COLS - 2 },
            (r.column ? `${r.column}${r.value ? " " + JSON.stringify(r.value) : ""}: ` : "") + r.reason)));
      });
      out.push(detailRowEl(cardKind, name, BUS_COLS, busDetail(row, derived, entry, editable)));
      i += 1;
    };
    const items = busSheet.derived.filter((d) => (kind === "bus") === (d.kind === "bus"))
      .map((d) => [d.bus, d.key, entries[d.key], d]);
    // Without the bus sheet's payload yet, the plan's own objects.
    if (!busSheet.loaded) {
      Object.keys(entries).forEach((key) => {
        const e = entries[key] || {};
        const label = kind === "bus" ? `Bus ${e.index}` : `${e.kind === "main" ? "Main" : "Matrix"} ${e.index}`;
        if (!items.some(([l]) => l === label)) items.push([label, key, e, null]);
      });
    }
    // A sheet row the plan does not have yet (an added bus) is drawn in its
    // place by number, not after the rest.
    busSheet.rows.filter((r) => !items.some(([l]) => l === r.label)
      && (kind === "bus") === (busKindOf(r.label) === "bus"))
      .forEach((r) => items.push([r.label, null, null, null]));
    items.sort((a, b) => deskOrder(a[0]) - deskOrder(b[0]))
      .forEach(([label, key, entry, derived]) => { if (!drawn[label]) draw(label, key, entry, derived); });
    return out;
  }

  function busTableHead(kind) {
    return h("thead", null, h("tr", null,
      h("th", { class: "col-num", title: kind === "bus" ? "The bus number apply writes it to, in the color it sets"
        : "The Main (M) or Matrix (MX) this row is" }, "#"),
      h("th", { class: "col-expand" }, h("span", { class: "visually-hidden" }, "Expand")),
      BUS_ROW_COLS.map((col) => h("th", { class: `col-bus-${col}` }, busHead(col))),
      removeTh(), findingsTh()));
  }

  function busTable(busses, display) {
    return h("div", { class: "table-wrap ct-wrap" },
      h("table", { class: "ct ct-compact ct-sheet", id: "plan-busses-table" },
        busTableHead("bus"), h("tbody", null, busSheetRows("bus", busses, display, "bus"))));
  }

  function outputTable(outputs, display) {
    return h("div", { class: "table-wrap ct-wrap" },
      h("table", { class: "ct ct-compact ct-sheet", id: "plan-outputs-table" },
        busTableHead("output"), h("tbody", null, busSheetRows("output", outputs, display, "output"))));
  }

  // The Save, Discard and Unsaved badge in a block's header, and the note at
  // the top of its box. Busses and Mains and Matrix write one file, so each carries
  // the same controls, wired to the one editor.
  // Add a bus, Add a socket and Add a slot sit at the foot of their tables,
  // where the new row appears: `addButton`.
  function busControls() {
    if (!busSheet.editable) return null;
    const locked = busSheet.refusals.length
      ? `Save is locked: ${busSheet.refusals.length} cell(s) cannot work on the desk -- see the red rows.`
      : "";
    return [
      h("span", { class: "state is-warn bus-dirty-badge", hidden: !busSheet.dirty }, "Unsaved changes"),
      h("button", { type: "button", class: "btn btn-secondary btn-sm", "data-bus-discard": true,
                    hidden: !busSheet.dirty }, "Discard"),
      // Hidden until there is something to save, as the
      // Channels Save is; locked, with the reason, while a cell is refused.
      h("button", { type: "button", class: "btn btn-primary btn-sm", "data-bus-save": true,
                    title: locked || "Save busses.csv", hidden: !(busSheet.dirty || busSheet.behind),
                    disabled: !!busSheet.refusals.length || !!busSheet.saving }, "Save busses.csv"),
    ];
  }

  // A block's Add button, under its table, where the row it adds appears.
  function addButton(editable, attr, label) {
    return editable ? h("div", { class: "sheet-add" },
      h("button", { type: "button", class: "btn btn-secondary btn-sm", [attr]: true }, label)) : null;
  }

  function lockedNote(sheet) {
    return sheet.refusals.length
      ? h("div", { class: "sheet-refusals", role: "alert" }, h("strong", null, "Save is locked:"),
          ` ${sheet.refusals.length} cell(s) cannot work on the desk, each named in red under its row.`)
      : null;
  }

  function saveNote(sheet) {
    return sheet.note
      ? h("div", { class: `save-note is-${sheet.noteKind || "ok"}`, role: "status" }, sheet.note) : null;
  }

  function behindNote(sheet, file) {
    return sheet.editable && sheet.behind && !sheet.dirty
      ? h("div", { class: "save-note is-warn", role: "status" }, `${file} says things this plan does not ` +
          "have yet (a rebuild replaced them, or it was edited in another program). Save lays the " +
          "sheet onto the plan.")
      : null;
  }

  function busNoteBox() {
    return [h("div", { class: "sheet-note" }, busSheet.editable ? (planless() ? NO_PLAN_NOTE : BUS_NOTE)
        : "Read-only: " + busReadOnlyWhy()),
      behindNote(busSheet, "busses.csv"), lockedNote(busSheet), saveNote(busSheet)];
  }

  // The plan on screen is the open show's own plan.json, and the show is
  // not the demo: only then are its sheets edited here.
  function planIsBundlesHere() {
    const b = SP_ && SP_.bundle ? SP_.bundle() : null;
    return !!(b && !b.demo && planIsBundles());
  }

  function busReadOnlyWhy() {
    if (SP_ && SP_.bundle && SP_.bundle() && SP_.bundle().demo) return "the demo show cannot be edited.";
    if (!(SP_ && SP_.bundle && SP_.bundle())) return "there is no show open, so there is no busses.csv to edit.";
    return "this plan is not the open show's plan.json, so it is shown as the plan has it.";
  }

  // ---- the User signals and patches table: user.csv --------
  //
  // One row per USR slot the show uses, in the desk's words: the slot, what
  // it takes (a strip for a user signal, an input socket for a user patch),
  // a user signal's tap and leg, and its name. What reads a slot -- an
  // output fed from it, a channel patched from it -- is shown, as badges,
  // and set in Outputs or Channels. Save writes the whole file.
  const USER_NOTE = "The desk's USR slots this show uses, one row each, in the desk's words. A " +
    "user signal (USR 1-24) takes a channel, aux, bus, Main or Matrix before or after its fader; a " +
    "user patch (USR 25-56) takes an input socket as it is. An output or a channel fed from a slot " +
    "reads it: that is set in Outputs or Channels. Type OFF as the source to take a slot out. " +
    "Save writes user.csv and updates the build plan.";
  // `columns` is the server's (`user_sheet.COLUMNS`).
  const userSheet = {
    loaded: false, source: null, columns: [], rows: [], original: [], readers: {}, dirty: false,
    refusals: [], note: "", noteKind: "", behind: false, editable: false,
  };

  function userSlotNumber(text) {
    const m = /^\s*(?:usr\s*)?(\d+)\s*$/i.exec(String(text || ""));
    return m ? Number(m[1]) : null;
  }

  function userKind(n) {
    if (n >= 1 && n <= 24) return "user signal";
    if (n >= 25 && n <= 56) return "user patch";
    return "";
  }

  function loadUserSheetPayload(data) {
    userSheet.loaded = true;
    userSheet.source = data.user_sheet || null;
    userSheet.columns = (userSheet.source && userSheet.source.columns) || [];
    const rows = (userSheet.source && userSheet.source.present ? userSheet.source.rows : data.derived) || [];
    userSheet.rows = rows.map((r) => Object.assign({}, r));
    userSheet.original = rows.map((r) => Object.assign({}, r));
    userSheet.readers = data.readers || {};
    userSheet.dirty = false;
    userSheet.refusals = [];
    userSheet.behind = !!data.plan_behind;
  }

  function userRowEdited(i, col) {
    const now = userSheet.rows[i] || {};
    const was = userSheet.original[i] || {};
    return (now[col] || "") !== (was[col] || "");
  }

  function userRefusals(label, col) {
    return userSheet.refusals.filter((r) => r.row === label && (col === undefined || r.column === col));
  }

  // Consecutive sockets of one group as one badge: `CRD 27-28`.
  function socketSpans(list) {
    const spans = [];
    list.forEach((words) => {
      const m = /^(.*\D)\s*(\d+)$/.exec(String(words));
      if (!m) { spans.push([words, null, null]); return; }
      const group = m[1].trim();
      const n = Number(m[2]);
      const last = spans[spans.length - 1];
      if (last && last[0] === group && last[2] === n - 1) last[2] = n;
      else spans.push([group, n, n]);
    });
    return spans.map(([g, a, b]) => (a == null ? g : (a === b ? `${g} ${a}` : `${g} ${a}-${b}`)));
  }

  // The name beside a source: the strip's, or the channel on the socket.
  function userSourceName(plan, slot, text) {
    const m = /^\s*(CH|AUX|BUS|MAIN|MTX)\s*(\d+)\s*$/i.exec(String(text || ""));
    if (m) {
      const group = m[1].toUpperCase();
      const n = Number(m[2]);
      if (group === "CH" || group === "AUX") {
        const bank = group === "CH" ? "ch" : "aux";
        const ch = (plan.channels || []).find((c) => c.channel === n && (c.bank || "ch") === bank);
        return ch ? ch.name || "" : "";
      }
      if (group === "BUS") {
        const key = Object.keys(plan.busses || {}).find((k) => (plan.busses[k] || {}).index === n);
        return key || "";
      }
      const kind = group === "MAIN" ? "main" : "matrix";
      const key = Object.keys(plan.outputs || {}).find((k) => (plan.outputs[k] || {}).kind === kind &&
        (plan.outputs[k] || {}).index === n);
      return key || "";
    }
    const s = /^\s*(?:AES50-)?([A-Z]+)\s*(\d+)\s*$/i.exec(String(text || ""));
    if (!s) return "";
    const group = s[1].toUpperCase();
    const n = Number(s[2]);
    const ch = (plan.channels || []).find((c) => c.patch && c.patch.group === group &&
      (c.patch.sockets || []).indexOf(n) !== -1);
    return ch ? ch.name || "" : "";
  }

  function userSelect(i, col, value, choices, extra) {
    const options = choices.slice();
    if (value && options.indexOf(value) === -1) options.push(value);
    return h("select", { class: `cell-select${extra}`, "data-user-row": i, "data-user-col": col,
                         "aria-label": `${(userSheet.rows[i] || {}).slot || "new slot"} ${col}` },
      h("option", { value: "", selected: !value }, "—"),
      options.map((o) => h("option", { value: o, selected: o === value }, o)));
  }

  function userTable(plan) {
    const editable = userSheet.editable;
    const rows = [];
    userSheet.rows.forEach((row, i) => {
      const n = userSlotNumber(row.slot);
      const label = n != null ? `USR ${n}` : (row.slot || "");
      const kind = n != null ? userKind(n) : "";
      const refused = userRefusals(label);
      const mark = (col) => (userRowEdited(i, col) ? " is-edited" : "") +
        (userRefusals(label, col).length ? " is-refused" : "");
      const field = (col, value, size) => editable
        ? h("input", { type: "text", class: `cell-text${mark(col)}`, "data-user-row": i, "data-user-col": col,
                       "aria-label": `${label || "new slot"} ${col}`, value: value || "", size: size || null })
        : (value || dashEl());
      const isPatch = kind === "user patch";
      const tapLeg = (col, choices) => {
        if (isPatch && !(row[col] || "")) return h("span", { class: "setup-dim" }, dashEl());
        return editable ? userSelect(i, col, row[col] || "", choices, mark(col)) : (row[col] || dashEl());
      };
      const reads = socketSpans(userSheet.readers[String(n)] || []);
      const name = userSourceName(plan, n, row.source);
      const removed = isRemoved(row.source);
      rows.push(h("tr", { class: `row-primary${i % 2 ? " alt" : ""}${refused.length ? " row-refused" : ""}` +
                                 `${removed ? " row-removed" : ""} user-row`, "data-user-label": label },
        h("td", { class: "col-user-slot" },
          editable && userRowEdited(i, "slot") && !(userSheet.original[i] || {}).slot
            ? field("slot", row.slot, 7) : h("span", { class: "badge-ro user-slot" }, label),
          kind ? [" ", h("span", { class: "user-kind" }, kind)] : null),
        h("td", { class: "cell-input col-user-source" }, field("source", row.source),
          name ? [" ", h("span", { class: "setup-dim user-src-name" }, name)] : null,
          removed ? removedTag("user.csv", !userRowEdited(i, "source")) : null),
        h("td", { class: "cell-input col-user-tap" }, tapLeg("tap", ["PRE", "POST"])),
        h("td", { class: "cell-input col-user-leg" }, tapLeg("leg", ["L+R", "L", "R"])),
        h("td", { class: "cell-input col-user-name" }, field("name", row.name)),
        h("td", { class: "col-user-readby" }, reads.length
          ? reads.map((r) => h("span", { class: "badge-ro", title: `${r} is fed from ${label}` }, r))
          : h("span", { class: "setup-dim" },
              `read by nothing yet${editable ? ": patch an output or a channel to " + label : ""}`)),
        removeCell("data-user-remove", String(i), editable && !removed)));
      refused.forEach((r) => {
        rows.push(h("tr", { class: "row-refusal" }, h("td"), h("td", { colspan: 6 },
          (r.column ? `${r.column}${r.value ? " " + JSON.stringify(r.value) : ""}: ` : "") + r.reason)));
      });
    });
    return h("div", { class: "table-wrap ct-wrap" },
      h("table", { class: "ct ct-compact ct-sheet", id: "plan-user-table" },
        h("thead", null, h("tr", null,
          h("th", { class: "col-user-slot" }, "Slot"),
          h("th", { class: "col-user-source", title: "What the slot takes: a strip (user signal) or an input socket (user patch)" }, "Source"),
          h("th", { class: "col-user-tap", title: "A user signal's tap: before (PRE) or after (POST) its fader" }, "Tap"),
          h("th", { class: "col-user-leg", title: "Which side of a stereo strip: both summed, left or right" }, "Leg"),
          h("th", { class: "col-user-name" }, "Name"),
          h("th", { class: "col-user-readby", title: "The outputs and channels fed from this slot: set those in Outputs or Channels" }, "Read by"),
          removeTh())),
        h("tbody", null, rows)));
  }

  function userControls() {
    if (!userSheet.editable) return null;
    const locked = userSheet.refusals.length
      ? `Save is locked: ${userSheet.refusals.length} cell(s) cannot work on the desk -- see the red rows.`
      : "";
    return [
      h("span", { class: "state is-warn user-dirty-badge", hidden: !userSheet.dirty }, "Unsaved changes"),
      h("button", { type: "button", class: "btn btn-secondary btn-sm", "data-user-discard": true,
                    hidden: !userSheet.dirty }, "Discard"),
      h("button", { type: "button", class: "btn btn-primary btn-sm", "data-user-save": true,
                    title: locked || "Save user.csv", hidden: !(userSheet.dirty || userSheet.behind),
                    disabled: !!userSheet.refusals.length || !!userSheet.saving }, "Save user.csv"),
    ];
  }

  function userNoteBox() {
    return [h("div", { class: "sheet-note" }, userSheet.editable ? USER_NOTE
      : "Read-only: " + busReadOnlyWhy().replace("busses.csv", "user.csv")),
      behindNote(userSheet, "user.csv"), lockedNote(userSheet), saveNote(userSheet)];
  }

  // ---- the Outputs table: outputs.csv --------------------
  //
  // One row per output socket the desk patches, in the desk's words: the
  // socket, what feeds it, notes. Runs of sockets that go up together, fed
  // by sources that go up together, show folded as one line of read-only
  // badges; open one to edit its rows. A show with no outputs.csv yet shows
  // the plan's own rows, and its first Save writes the file. The row's left
  // edge says what feeds it; the swatch is the desk's own colour for the
  // source.
  const OUT_NOTE = "Every output socket the desk patches, one row each: what feeds it, in the " +
    "desk's own words. Runs that go up together show as one line; open one to edit its rows. A row " +
    "may be typed as a run too (USB 1-16 from AES50-A 1-16), and Save writes it one row per socket. " +
    "Type OFF as the source to disconnect a socket. Monitor 1 (the phones) and Monitor 2 (the monitor " +
    "speakers) say what each monitor listens to: a Main, Matrix, Bus or Aux (Matrix 4). Save writes " +
    "outputs.csv and updates the build plan.";
  const OUT_KINDS = [["split", "straight from an input socket"], ["mix", "a bus, Main or Matrix"],
    ["usr", "a user signal or patch (USR)"], ["other", "a send, the monitor or the oscillator"]];
  // `columns` is the server's (`outputs_sheet.COLUMNS`).
  const outSheet = {
    loaded: false, source: null, columns: [], rows: [], original: [], display: { sockets: {}, objects: {} },
    dirty: false, refusals: [], note: "", noteKind: "", behind: false, editable: false, open: {},
  };
  const OUT_OBJECT_WORDS = { bus: "Bus", main: "Main", matrix: "Matrix", mtx: "Matrix", mx: "Matrix" };

  // `LCL 3` -> {group: "LCL", n: 3}; `AES50-B 12` keeps its whole group.
  function outParseSocket(text) {
    const m = /^\s*(AES50-[ABC]|[A-Z]+)\s*(\d+)\s*$/i.exec(String(text || ""));
    return m && !/^monitor$/i.test(m[1]) ? { group: m[1].toUpperCase(), n: Number(m[2]) } : null;
  }

  // A monitor row: `Monitor 1` (the phones) or `Monitor 2`
  // (the monitor speakers), and the Main, Matrix, Bus or Aux it listens to.
  function outMonitor(text) {
    const m = /^\s*monitor\s*(\d+)\s*$/i.exec(String(text || ""));
    return m ? Number(m[1]) : null;
  }

  function outMonitorSource(text) {
    const m = /^\s*(bus|main|matrix|mtx|mx|aux)\s*\.?\s*(\d+)\s*[LR]?\s*$/i.exec(String(text || ""));
    if (!m) return null;
    const kind = m[1].toLowerCase() === "aux" ? "Aux" : OUT_OBJECT_WORDS[m[1].toLowerCase()];
    return { kind: "other", group: kind, n: Number(m[2]), obj: `${kind} ${Number(m[2])}` };
  }

  function outRowSource(row) {
    return outMonitor(row && row.output) !== null ? outMonitorSource(row && row.source)
      : outParseSource(row && row.source);
  }

  // A source cell: an input socket (`split`), a bus's, Main's or Matrix's
  // side (`mix`, with its object, `Bus 9`), a user signal or patch (`usr`),
  // or a send, the monitor or the oscillator (`other`). Null for OFF, a
  // blank, or words the server will refuse.
  function outParseSource(text) {
    const t = String(text || "").trim();
    let m = /^(bus|main|matrix|mtx|mx)\s*(\d+)\s*([LR])$/i.exec(t);
    if (m) {
      const kind = OUT_OBJECT_WORDS[m[1].toLowerCase()];
      const n = Number(m[2]);
      return { kind: "mix", group: kind, n: 2 * n - (m[3].toUpperCase() === "L" ? 1 : 0),
        obj: `${kind} ${n}`, side: m[3].toUpperCase() };
    }
    m = /^(USR|SEND|MON|OSC)\s*(\d+)$/i.exec(t);
    if (m) return { kind: m[1].toUpperCase() === "USR" ? "usr" : "other", group: m[1].toUpperCase(), n: Number(m[2]) };
    const s = outParseSocket(t);
    return s && !/^OFF$/i.test(t) ? { kind: "split", group: s.group, n: s.n } : null;
  }

  function outLabel(row) {
    const s = outParseSocket(row && row.output);
    const monitor = outMonitor(row && row.output);
    if (monitor !== null) return `Monitor ${monitor}`;
    return s ? `${s.group} ${s.n}` : String((row && row.output) || "").trim();
  }

  function loadOutputsSheetPayload(data) {
    outSheet.loaded = true;
    outSheet.source = data.outputs_sheet || null;
    outSheet.columns = (outSheet.source && outSheet.source.columns) || [];
    const rows = (outSheet.source ? outSheet.source.rows : data.derived) || [];
    outSheet.rows = rows.map((r) => Object.assign({}, r));
    outSheet.original = rows.map((r) => Object.assign({}, r));
    outSheet.display = data.display || { sockets: {}, objects: {} };
    outSheet.dirty = false;
    outSheet.refusals = [];
    outSheet.behind = !!data.plan_behind;
  }

  function outRowEdited(i, col) {
    const now = outSheet.rows[i] || {};
    const was = outSheet.original[i] || {};
    return (now[col] || "") !== (was[col] || "");
  }

  function outRefusals(label, col) {
    return outSheet.refusals.filter((r) => r.row === label && (col === undefined || r.column === col));
  }

  // Whether `row` carries on the run `prev` ends: the next socket of the same
  // group, fed by the next source of the same group, a bus's, Main's or
  // Matrix's run staying on its one object.
  function outFollows(prev, row) {
    const out = outParseSocket((row || {}).output);
    const src = outParseSource((row || {}).source);
    const pOut = outParseSocket((prev || {}).output);
    const pSrc = outParseSource((prev || {}).source);
    return !!(out && src && pOut && pSrc && out.group === pOut.group && out.n === pOut.n + 1 &&
      src.kind === pSrc.kind && src.group === pSrc.group && src.n === pSrc.n + 1 &&
      (src.kind !== "mix" || src.obj === pSrc.obj));
  }

  // The rows as runs. Folded from the sheet as it was read, so an edit never
  // folds rows together under the cursor; then each run is cut wherever its
  // rows as they are now stop following on: USB 1-9 with its
  // first row made USB 17 is USB 17 and USB 2-9, never "USB 17-9". A piece
  // keeps its run's open state (`parent`), so the rows being edited stay in
  // view. Each run is a list of row indexes.
  function outRuns() {
    const read = [];
    outSheet.rows.forEach((_row, i) => {
      const last = read.length ? read[read.length - 1] : null;
      if (last && outFollows(outSheet.original[last[last.length - 1]], outSheet.original[i])) {
        last.push(i);
      } else {
        read.push([i]);
      }
    });
    const runs = [];
    read.forEach((run) => {
      const parent = (outSheet.original[run[0]] || {}).output || "";
      let piece = [run[0]];
      const keep = () => { piece.parent = parent; runs.push(piece); };
      run.slice(1).forEach((i) => {
        if (outFollows(outSheet.rows[piece[piece.length - 1]], outSheet.rows[i])) {
          piece.push(i);
        } else {
          keep();
          piece = [i];
        }
      });
      keep();
    });
    return runs;
  }

  // A run's header, from its rows as they are now: a run whose
  // rows were renumbered says so. `outRuns` has cut a run wherever its rows
  // stop following on, so the range is never backwards or gapped.
  function outRunWords(run) {
    const words = (rows) => {
      const first = rows[run[0]] || {};
      const last = rows[run[run.length - 1]] || {};
      const a = outParseSocket(first.output);
      const b = outParseSocket(last.output);
      const src = outParseSource(first.source);
      const end = outParseSource(last.source);
      if (!a || !b || a.group !== b.group || !src || !end || src.group !== end.group) return null;
      const output = `${a.group} ${a.n}-${b.n}`;
      const source = src.kind === "mix"
        ? (src.obj === end.obj ? `${src.obj} L-R` : `${src.obj} ${src.side}-${end.obj} ${end.side}`)
        : `${src.group} ${src.n}-${end.n}`;
      return [output, source];
    };
    return words(outSheet.rows) || words(outSheet.original);
  }

  function outSwatch(src) {
    const d = outSheet.display || {};
    let colour = null;
    if (src && src.obj) colour = ((d.objects || {})[src.obj] || {}).colour;
    else if (src && src.kind === "split") colour = (d.sockets || {})[`${src.group} ${src.n}`];
    if (!colour) return h("span", { class: "out-no-swatch", "aria-hidden": "true" });
    const what = src.obj ? src.obj : `${src.group} ${src.n}`;
    return h("span", { class: "colour-chip", "data-colour": colour,
      title: `${colour.charAt(0).toUpperCase() + colour.slice(1)}, the desk's color for ${what}` });
  }

  function outObjectName(src) {
    if (!src || !src.obj) return null;
    const name = (((outSheet.display || {}).objects || {})[src.obj] || {}).name || "";
    return name && name !== src.obj ? [" ", h("span", { class: "setup-dim out-objname" }, name)] : null;
  }

  function outRowEls(i, alt, member) {
    const row = outSheet.rows[i];
    const label = outLabel(row);
    const editable = outSheet.editable;
    const src = outRowSource(row);
    const refused = outRefusals(label);
    const removed = isRemoved(row.source);
    const mark = (col) => (outRowEdited(i, col) ? " is-edited" : "") +
      (outRefusals(label, col).length ? " is-refused" : "");
    const field = (col, extra) => editable
      ? h("input", { type: "text", class: `cell-text${mark(col)}${extra || ""}`, "data-out-row": i,
                     "data-out-col": col, "aria-label": `${label || "new socket"} ${col}`, value: row[col] || "",
                     title: row[col] || "" })
      : h("span", { class: "out-text" }, row[col] || dashEl());
    const out = [h("tr", { class: `row-primary out-row out-kind-${src ? src.kind : "none"}${alt ? " alt" : ""}` +
                                  `${member ? " out-run-member" : ""}${refused.length ? " row-refused" : ""}` +
                                  `${removed ? " row-removed" : ""}`, "data-out-label": label },
      h("td", { class: "col-expand" }),
      h("td", { class: "cell-input col-out-output" }, field("output")),
      h("td", { class: "cell-input col-out-source" }, h("span", { class: "out-arrow", "aria-hidden": "true" }, "\u2190"),
        outSwatch(src), field("source"), outObjectName(src),
        removed ? removedTag("outputs.csv", !outRowEdited(i, "source")) : null),
      h("td", { class: "cell-input col-out-notes" }, field("notes")),
      removeCell("data-out-remove", String(i), editable && !removed),
      findingsCellEl(cardId("socket", label)))];
    refused.forEach((r) => {
      out.push(h("tr", { class: "row-refusal" }, h("td"), h("td", { colspan: 5 },
        (r.column ? `${r.column}${r.value ? " " + JSON.stringify(r.value) : ""}: ` : "") + r.reason)));
    });
    return out;
  }

  function outRunEl(run, alt, open) {
    const [output, source] = outRunWords(run);
    const src = outParseSource((outSheet.original[run[0]] || {}).source);
    const key = (outSheet.original[run[0]] || {}).output || "";
    const what = open ? "hide" : "show";
    const cell = (text) => open ? h("span", { class: "out-run-text" }, text)
      : h("span", { class: "badge-ro out-badge", title: `Open the run to edit its ${run.length} sockets` }, text);
    return h("tr", { class: `row-primary out-run ${open ? "out-run-open" : "out-run-closed"} ` +
                            `out-kind-${src ? src.kind : "none"}${alt ? " alt" : ""}`, "data-out-run": key },
      h("td", { class: "col-expand" },
        h("button", { type: "button", class: "row-expand-btn", "data-out-toggle": key,
                      "aria-expanded": open ? "true" : "false",
                      "aria-label": `${output}: ${what} its ${run.length} rows` },
          h("span", { class: "chevron", "aria-hidden": "true" }, "\u25B8"))),
      h("td", { class: "col-out-output" }, cell(output)),
      h("td", { class: "col-out-source" }, h("span", { class: "out-arrow", "aria-hidden": "true" }, "\u2190"),
        outSwatch(src), cell(source), outObjectName(src)),
      h("td", { class: "col-out-notes" }),
      removeCell("data-out-remove-run", key,
        outSheet.editable && !run.every((i) => isRemoved((outSheet.rows[i] || {}).source))),
      h("td", { class: "col-findings" }));
  }

  function outputsTable() {
    const rows = [];
    let alt = false;
    outRuns().forEach((run) => {
      if (run.length === 1) {
        rows.push(outRowEls(run[0], alt, false));
      } else {
        const key = (outSheet.original[run[0]] || {}).output || "";
        // A run with an edited or refused row stays open: its rows are where
        // the edit is.
        const busy = run.some((i) => outSheet.columns.some((c) => outRowEdited(i, c)) ||
          outRefusals(outLabel(outSheet.rows[i])).length);
        const open = !!outSheet.open[key] || !!outSheet.open[run.parent] || busy;
        rows.push(outRunEl(run, alt, open));
        if (open) run.forEach((i, j) => { rows.push(outRowEls(i, j % 2 === 1, true)); });
      }
      alt = !alt;
    });
    return h("div", { class: "table-wrap ct-wrap" },
      h("table", { class: "ct ct-compact ct-sheet", id: "plan-sockets-table" },
        h("thead", null, h("tr", null,
          h("th", { class: "col-expand" }, h("span", { class: "visually-hidden" }, "Expand")),
          h("th", { class: "col-out-output", title: "The output socket, as the desk names it" }, "Output"),
          h("th", { class: "col-out-source", title: "What feeds it: one of the desk's source groups and a number" }, "Source"),
          h("th", { class: "col-out-notes" }, "Notes"), removeTh(), findingsTh())),
        h("tbody", null, rows)));
  }

  function outControls() {
    if (!outSheet.editable) return null;
    const locked = outSheet.refusals.length
      ? `Save is locked: ${outSheet.refusals.length} cell(s) cannot work on the desk -- see the red rows.`
      : "";
    const unsaved = outSheet.dirty || outSheet.behind || !(outSheet.source && outSheet.source.present);
    return [
      h("span", { class: "state is-warn out-dirty-badge", hidden: !outSheet.dirty }, "Unsaved changes"),
      h("button", { type: "button", class: "btn btn-secondary btn-sm", "data-out-discard": true,
                    hidden: !outSheet.dirty }, "Discard"),
      h("button", { type: "button", class: "btn btn-primary btn-sm", "data-out-save": true,
                    title: locked || "Save outputs.csv", hidden: !unsaved,
                    disabled: !!outSheet.refusals.length || !!outSheet.saving }, "Save outputs.csv"),
    ];
  }

  function outNoteBox() {
    const fresh = outSheet.editable && outSheet.source && !outSheet.source.present && !outSheet.dirty
      ? h("div", { class: "save-note is-warn", role: "status" }, "This show has no outputs.csv yet -- these are " +
          "the plan's outputs. Save writes outputs.csv, which will then take priority over " +
          "conventions and instructions during a build.")
      : null;
    const legend = h("div", { class: "out-legend", "aria-label": "What the edge of a row says" },
      OUT_KINDS.map(([kind, words]) => h("span", { class: `out-key out-kind-${kind}` }, words)),
      h("span", { class: "out-key-note" }, h("span", { class: "colour-chip", "data-colour": "red" }),
        "the desk's own color for the source"));
    return [h("div", { class: "sheet-note" }, outSheet.editable
      ? (planless() ? OUT_NOTE.replace(/ Save writes outputs\.csv and updates the build plan\.$/, " " + NO_PLAN_NOTE) : OUT_NOTE)
      : "Read-only: " + busReadOnlyWhy().replace("busses.csv", "outputs.csv")),
      fresh, behindNote(outSheet, "outputs.csv"), lockedNote(outSheet), saveNote(outSheet), legend];
  }

  // A bus's, Main's or Matrix's sockets, as the Outputs table has them now:
  // read-only badges in its Busses or Mains and Matrix row (edit them in
  // Outputs).
  function busOutputBadges(label, derived) {
    let words = [];
    if (outSheet.loaded) {
      outSheet.rows.forEach((row) => {
        const src = outParseSource(row.source);
        if (src && src.kind === "mix" && src.obj === label) words.push(outLabel(row));
      });
      words = socketSpans(words);
    } else if (derived && derived.outputs) {
      words = String(derived.outputs).split(/[;,]/).map((w) => w.trim()).filter((w) => w);
    }
    if (!words.length) return h("span", { class: "setup-dim" }, dashEl());
    return words.map((w) => h("span", { class: "badge-ro", title: `${w} carries ${label}; edit it in Outputs` }, w));
  }

  // ---- the table's own controls ----------------------------------------
  // Kept across a redraw (an edit in step 02, a Save, a rebuild): which
  // column groups are open, and which rows.

  const tableState = { open: {} };

  function setDetail(row, open) {
    if (!row || !row.id) return;
    const button = row.querySelector(".row-expand-btn");
    const detail = document.getElementById(row.id + "-detail");
    if (!button || !detail) return;
    button.setAttribute("aria-expanded", String(open));
    detail.hidden = !open;
    if (open) tableState.open[row.id] = true;
    else delete tableState.open[row.id];
  }

  function restoreOpenRows() {
    Object.keys(tableState.open).forEach((id) => setDetail(document.getElementById(id), true));
  }

  // Wired once, on the container the tables are drawn into, so a redraw
  // does not have to re-bind anything.
  function bindTableEvents(container) {
    container.addEventListener("click", (ev) => {
      // An Outputs run folds and unfolds its own rows.
      const runToggle = ev.target.closest("[data-out-toggle]");
      if (runToggle) { toggleOutRun(runToggle.dataset.outToggle); return; }
      const expand = ev.target.closest(".row-expand-btn");
      if (expand) {
        const row = expand.closest("tr.row-primary");
        setDetail(row, expand.getAttribute("aria-expanded") !== "true");
        return;
      }
      const newSheet = ev.target.closest("[data-new-sheet]");
      if (newSheet) { newDeskSheet(newSheet.dataset.newSheet); return; }
      if (ev.target.closest("[data-bus-save]")) {
        saveBusSheet();
        return;
      }
      if (ev.target.closest("[data-bus-discard]")) {
        discardBusSheet();
        return;
      }
      if (ev.target.closest("[data-user-save]")) { saveUserSheet(); return; }
      if (ev.target.closest("[data-user-discard]")) { discardUserSheet(); return; }
      if (ev.target.closest("[data-user-add]")) { addUserSlot(); return; }
      if (ev.target.closest("[data-out-save]")) { saveOutputsSheet(); return; }
      if (ev.target.closest("[data-out-discard]")) { discardOutputsSheet(); return; }
      if (ev.target.closest("[data-out-add]")) { addOutSocket(); return; }
      if (ev.target.closest("[data-bus-add]")) { addBusRow(); return; }
      const removeBus = ev.target.closest("[data-bus-remove]");
      if (removeBus) { removeBusRow(removeBus.dataset.busRemove); return; }
      const removeUser = ev.target.closest("[data-user-remove]");
      if (removeUser) { removeUserRow(Number(removeUser.dataset.userRemove)); return; }
      const removeRun = ev.target.closest("[data-out-remove-run]");
      if (removeRun) { removeOutRun(removeRun.dataset.outRemoveRun); return; }
      const removeOut = ev.target.closest("[data-out-remove]");
      if (removeOut) { removeOutRow(Number(removeOut.dataset.outRemove)); return; }
      const note = ev.target.closest("[data-note-key]");
      if (note && SP_ && SP_.inputEditor && SP_.inputEditor.editNote) {
        SP_.inputEditor.editNote(note.dataset.noteKey, note);
        return;
      }
      const badge = ev.target.closest(".fbadge");
      if (badge && SP_ && SP_.showFindings) {
        const td = badge.closest("[data-findings-for]");
        const list = td ? rowFindings(td.dataset.findingsFor)[badge.dataset.sev] || [] : [];
        SP_.showFindings(list);
        return;
      }
      const remove = ev.target.closest("[data-input-remove]");
      if (remove && SP_ && SP_.inputEditor) SP_.inputEditor.remove(remove.dataset.inputRemove);
    });
    const edit = (ev) => {
      const input = ev.target;
      if (input.dataset && input.dataset.busCol) {
        if ((input.tagName === "SELECT") !== (ev.type === "change")) return;
        editBusCell(input);
        return;
      }
      if (input.dataset && input.dataset.userCol) {
        if ((input.tagName === "SELECT") !== (ev.type === "change")) return;
        editUserCell(input);
        return;
      }
      if (input.dataset && input.dataset.outCol) {
        if (ev.type === "change") return;
        editOutCell(input);
        return;
      }
      if (!input.dataset || !input.dataset.inputCol || !SP_ || !SP_.inputEditor) return;
      const col = input.dataset.inputCol;
      if ((col === "phantom") !== (ev.type === "change")) return;
      SP_.inputEditor.set(input.dataset.inputKey, col, col === "phantom" ? input.checked : input.value);
    };
    container.addEventListener("input", edit);
    container.addEventListener("change", edit);
    // A finding's jump link landed on a row: open what is behind it.
    container.addEventListener("atoo:jump", (ev) => {
      const row = ev.target.closest && ev.target.closest("tr.row-primary");
      if (row) setDetail(row, true);
    });
  }

  // An edit made in step 04 does not redraw the table under the cursor;
  // it only re-marks the rows step 02 says are incomplete.
  function markRowProblems() {
    if (!SP_ || !SP_.inputEditor) return;
    SP_.inputEditor.rows().forEach((row) => {
      document.querySelectorAll('#plan-rows tr[data-input-key="' + CSS.escape(row.key) + '"]').forEach((tr) => {
        tr.classList.toggle("row-invalid", !!row.problems);
        tr.title = row.problems;
      });
    });
  }

  // ---- the Findings column ---------------------------------------------
  // One per row: coloured badges counting that row's
  // findings in the dock -- E (errors, red), W (warnings, amber), I
  // (info: something to review, drawn outlined so it never outshouts a
  // warning) and N (notes: an inferred choice announces itself as a NOTE,
  // the quietest). A finding belongs to a row when one of its jump links lands
  // on that row (`#plan-channel-kick`), or its `where` names it -- the
  // dock's own targeting (see findingRowIds). Ticked (addressed) findings
  // are not counted, as the dock's own count does not count them.
  // Redrawn whenever the dock is (`onFindingsChange`), and after every
  // table draw.
  // Each severity, worst first (the server's ladder), with
  // its badge letter and its word.
  const FINDING_SEVS = ((SP_ && SP_.severities && SP_.severities.names) || [])
    .map((sev) => [sev, sev.charAt(0).toUpperCase(), sev]);

  // The rows a finding is about: every row one of its jump links lands
  // on, and the row its structured `where` names (`channels[Snare].patch`)
  // -- which is how step 04 builds those jump links (`planObjectFor`), and
  // what reaches a finding whose own link goes elsewhere: Apply's
  // pre-flight verify of plan.json links to its own panel, but
  // `channels[Snare].patch` is still Snare's row.
  const WHERE_KINDS = { channels: "channel", busses: "bus", outputs: "output", direct_outputs: "socket" };

  function findingRowIds(f) {
    const ids = {};
    // FR-X.15c: a grouped item stands for its `members`, and belongs to
    // every row one of them is about.
    (Array.isArray(f.members) ? f.members : []).forEach((m) => {
      Object.assign(ids, findingRowIds(m));
    });
    (Array.isArray(f.jumps) ? f.jumps : []).forEach((j) => {
      if (j && typeof j.target === "string" && /^#plan-(channel|bus|output)-/.test(j.target)) {
        ids[j.target.slice(1)] = true;
      }
    });
    const m = /^(channels|busses|outputs|direct_outputs)\[([^\]]+)\]/.exec(f.where || "");
    if (m) ids[cardId(WHERE_KINDS[m[1]], m[2])] = true;
    return ids;
  }

  function rowFindings(id) {
    const out = Object.fromEntries(FINDING_SEVS.map(([sev]) => [sev, []]));
    if (!SP_ || !SP_.findings) return out;
    // What the dock shows: a finding two producers published
    // is one row there, so it is one on the badge too.
    (SP_.shownFindings ? SP_.shownFindings() : SP_.findings()).forEach((f) => {
      if (f._resolved) return;
      if (!findingRowIds(f)[id]) return;
      const sev = out[f.severity] ? f.severity : "note";
      out[sev].push(f);
    });
    return out;
  }

  // The rows saved, not built (Build Changes), by row id:
  // `paintSavedRows` fills it, and the Findings cell carries their tag.
  let savedRowIds = new Set();
  // `GET /api/build/changes`: the rows saved, not built, whether a model is
  // set up, and the standing preview.
  let changesState = { rows: [], model_ready: false, model_why: null, preview: null };

  function paintFindingBadges() {
    document.querySelectorAll("#plan-render [data-findings-for]").forEach((td) => {
      const found = rowFindings(td.dataset.findingsFor);
      td.replaceChildren(...FINDING_SEVS.filter(([sev]) => found[sev].length).map(([sev, letter, word]) => {
        const n = found[sev].length;
        const title = `${n} ${word}${n === 1 ? "" : "s"} about this row in the findings list -- click to find ` +
          (n === 1 ? "it" : "them");
        return h("button", { type: "button", class: `fbadge fbadge-${sev}`, "data-sev": sev, title: title,
                             "aria-label": title }, letter, h("span", { class: "fbadge-n" }, n));
      }));
      const saved = savedRowIds.has(td.dataset.findingsFor);
      if (saved) td.append(h("span", { class: "state is-warn saved-tag" }, "Saved, not built"));
      const tr = td.closest("tr");
      if (tr) tr.classList.toggle("row-unbuilt", saved);
    });
  }

  // ---- Build status -- surfaces plan["meta"], minus
  // its findings. After a plan is rebuilt
  // there is typically a very long list of warnings and info findings down
  // the page under the build status, and that is what the sidebar is for:
  // the plan's verify, critic and build findings are listed in the dock
  // and only there. This step keeps ONE line counting them, with a link
  // that opens the dock -- and says whether verify and the critic ran at
  // all, the one thing the dock cannot: `critic_findings` and
  // `verify_findings` are each None when that pass never ran, distinct
  // from an empty list/dict meaning it ran and found nothing.

  function countLine(counts) {
    const parts = [];
    // Worst first, as the server ranks them; "info" has no
    // plural.
    FINDING_SEVS.map(([sev]) => [sev, sev, sev === "info" ? sev : sev + "s"])
      .forEach(([sev, one, many]) => {
        if (counts[sev]) parts.push(counts[sev] + " " + (counts[sev] === 1 ? one : many));
      });
    return parts.join(", ");
  }

  function paintFindingsSummary() {
    const line = document.getElementById("plan-findings-summary");
    if (!line || !SP_) return;
    const meta = (current && current.plan && current.plan.meta) || {};
    const counts = Object.fromEntries(FINDING_SEVS.map(([sev]) => [sev, 0]));
    const shown = SP_.shownFindings ? SP_.shownFindings() : SP_.findings();
    shown.forEach((f) => {
      if (f._resolved || PLAN_PRODUCERS.indexOf(f._producer) === -1) return;
      counts[counts[f.severity] != null ? f.severity : "note"] += 1;
    });
    const ran = [];
    if (meta.verify_findings == null) ran.push("verify not run");
    if (meta.critic_findings == null) ran.push("critic not run");
    const text = countLine(counts);
    line.textContent = "";
    const words = document.createElement("span");
    words.textContent = (text ? "Findings: " + text : "No findings")
      + (ran.length ? " (" + ran.join(", ") + ")" : "");
    line.appendChild(words);
    if (text) {
      const link = document.createElement("button");
      link.type = "button";
      link.className = "findings-summary-link";
      link.textContent = "in Findings →";
      link.addEventListener("click", () => { if (SP_.revealDock) SP_.revealDock(); });
      line.appendChild(link);
    }
  }

  // Build log: each role's own
  // thinking-SUMMARY lines, with elapsed seconds -- kept for a human
  // reviewing a batch of builds later (`atoo lessons`), never
  // recomputed or re-sent anywhere from here. Collapsed by default: it
  // is the one block on this page nobody needs to see to build the
  // show, and a build can carry hundreds of lines of it.
  function renderBuildLog(buildLog) {
    if (!buildLog || !Object.keys(buildLog).length) return null;
    const roles = Object.keys(buildLog).sort().map((role) => {
      const entry = buildLog[role] || {};
      const notes = entry.notes || [];
      const usage = entry.usage || {};
      const usageBits = [];
      if (usage.input != null || usage.output != null) {
        // Claude's prompt cache. "in" is every input token;
        // what was read from and written to the cache follows it.
        const cacheBits = [];
        if (usage.cache_read) cacheBits.push(`${usage.cache_read} read from cache`);
        if (usage.cache_write) cacheBits.push(`${usage.cache_write} written to cache`);
        usageBits.push(`${usage.input != null ? usage.input : "?"} in` +
          (cacheBits.length ? ` (${cacheBits.join(", ")})` : "") +
          `, ${usage.output != null ? usage.output : "?"} out`);
      }
      // "~" marks an estimate (Claude reports no separate count).
      if (usage.thinking) {
        usageBits.push(`${usage.thinking_source === "reported" ? "" : "~"}${usage.thinking} thinking`);
      }
      if (usage.cost != null) usageBits.push(`$${usage.cost.toFixed(2)}`);
      // The critic and the watchlist run on their own model (Haiku by
      // default, 2026-09-28), so the heading names it: "critic
      // (claude-haiku-4-5, 41,771 in, ...)" reads differently from the
      // generator's line, and should.
      if (usage.model) usageBits.unshift(usage.model);
      if (usage.effort) usageBits.push(`effort ${usage.effort}`);
      return h("div", { class: "setup-buildlog-role" },
        h("h4", null, role,
          usageBits.length ? [" ", h("span", { class: "setup-dim" }, `(${usageBits.join(", ")})`)] : null),
        notes.length
          ? h("ul", { class: "setup-buildlog-notes" }, notes.map((n) => h("li", null,
              h("span", { class: "setup-dim" }, typeof n.t === "number" ? `${n.t.toFixed(1)}s` : "?"),
              " ", n.text || "")))
          : h("p", { class: "setup-dim" }, "No thinking-summary lines recorded."));
    });
    return h("details", { class: "setup-provenance setup-buildlog" }, h("summary", null, "Build log"), roles);
  }

  // ---- Step 04's Plan block -------------------------------
  // One block, three sections, in this order: Options (in
  // shell.html), Build output, and Changed since the last build. The
  // tables follow as blocks of their own. A block's header sits outside
  // its box; a section inside it has a grey caps heading.

  // The console models' names, for "built ... for a WING Compact": set by
  // the controller below from the startup data.
  let consoleNames = {};
  // `previous_generated_at` from GET /api/plan: when the plan this one
  // replaced was built, for "It replaced plan.previous.json, built 03:33".
  function fmtWhen(iso, timeOnly) {
    const d = new Date(iso);
    if (!iso || isNaN(d.getTime())) return iso ? String(iso) : "";
    const pad = (n) => String(n).padStart(2, "0");
    const time = pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes());
    if (timeOnly) return time;
    return d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate())
      + " " + time + " UTC";
  }

  function sameDay(a, b) {
    const x = new Date(a);
    const y = new Date(b);
    return !isNaN(x.getTime()) && !isNaN(y.getTime())
      && x.toISOString().slice(0, 10) === y.toISOString().slice(0, 10);
  }

  // "The plan in demo-show/plan.json, built 2026-10-13 13:39 UTC for a
  // WING Compact. It replaced plan.previous.json, built 03:33."
  function sourceLine(plan, where) {
    const meta = plan.meta || {};
    const path = where && (where.display_path || where.path);
    const out = [path ? ["The plan in ", h("code", { title: where.path || "" }, path)]
      : "The plan (no path recorded)"];
    if (meta.generated_at) out.push(`, built ${fmtWhen(meta.generated_at)}`);
    // Which WING this plan's socket numbers were checked
    // against. A plan built before then has no such field; say so rather
    // than leave it out.
    out.push(meta.console_model
      ? [" for a ", h("b", null, consoleNames[meta.console_model] || meta.console_model), "."]
      : [". ", h("span", { class: "meta" }, "Console model not stated -- built by an older version.")]);
    const changes = changesOf(plan);
    if (changes) {
      const prev = where && where.previous_generated_at;
      out.push(" ", h("span", { class: "meta" }, "It replaced ",
        h("code", null, changes.against || "plan.previous.json"),
        prev ? `, built ${fmtWhen(prev, sameDay(prev, meta.generated_at))}` : null, "."));
    }
    return out;
  }

  // Verify's verdict as one severity tag -- today's run when the server
  // ran verify now (`verify_now`, the open bundle's own plan), else the
  // one the build recorded -- then the line counting the findings
  // (`paintFindingsSummary`, redrawn whenever the dock is).
  function verifyLine(meta) {
    const v = (current && current.verify_now) || meta.verify_at_generation;
    let badge = null;
    if (v) {
      // Severity tags; a skipped verify is
      // a neutral state, not a note.
      let cls = "state";
      let label = v.summary || "Skipped";
      if (!v.skipped) {
        const errors = Number(v.error_count) || 0;
        const warnings = Number(v.warning_count) || 0;
        cls = "sev " + (errors ? "sev-error" : (warnings ? "sev-warning" : "sev-ok"));
        label = `Verify: ${errors} error${errors === 1 ? "" : "s"} · ` +
          `${warnings} warning${warnings === 1 ? "" : "s"}`;
      }
      badge = h("span", { class: cls, id: "plan-verify-badge" }, label);
    }
    return [badge, h("span", { class: "findings-summary", id: "plan-findings-summary" })];
  }

  // The plan in one line of counts (the plan stats could be condensed a lot).
  function factsLine(plan) {
    const channels = (plan.channels || []).filter((c) => c && typeof c === "object");
    const aux = channels.filter((c) => c.bank === "aux");
    const strips = channels.filter((c) => c.bank !== "aux");
    const stereo = strips.filter(isStereo).length;
    const count = (n, one, many, extra) => h("span", null, h("b", null, n), ` ${n === 1 ? one : many}`,
      extra ? [" ", h("span", { class: "meta" }, `(${extra})`)] : null);
    const n = (obj) => Object.keys(obj || {}).length;
    return h("p", { class: "facts", id: "plan-facts" },
      count(strips.length, "channel", "channels", stereo ? `${stereo} stereo` : ""),
      aux.length ? count(aux.length, "aux", "aux") : null,
      count(n(plan.busses), "bus", "busses"),
      count(n(plan.outputs), "output", "outputs"),
      count(n(plan.dcas), "DCA", "DCAs"),
      count(n(plan.mute_groups), "mute group", "mute groups"),
      count((plan.unassigned_inputs || []).length, "input left unassigned", "inputs left unassigned"));
  }

  // The model's notes and the build details go
  // together under ONE folded Details line, no more prominent than the
  // notes, to reduce clutter. A
  // `repair` note says how a slip in the model's reply was read -- build
  // plumbing, not a note about the show -- and is the "build details"
  // half.
  function detailsFold(plan) {
    const allNotes = plan.notes || [];
    const detailNotes = allNotes.filter(isDetailNote);
    const showNotes = allNotes.filter((n) => !isDetailNote(n));
    const meta = plan.meta || {};
    const log = renderBuildLog(meta.build_log);
    if (!allNotes.length && !log) return null;
    const bits = [];
    // Who wrote each note: a capture's choices, and a step 04
    // Save's, are not the model's.
    const NOTE_AUTHORS = [["capture", "from the capture"], ["sheets", "on the desk sheets"]];
    const byAuthor = NOTE_AUTHORS.map(([source, words]) =>
      [words, showNotes.filter((n) => n && n.source === source)]);
    const fromModel = showNotes.filter((n) => !(n && NOTE_AUTHORS.some(([s]) => s === n.source)));
    const count = (n, words) => `${n} note${n === 1 ? "" : "s"} ${words}`;
    if (fromModel.length) bits.push(count(fromModel.length, "from the model"));
    byAuthor.forEach(([words, notes]) => { if (notes.length) bits.push(count(notes.length, words)); });
    if (detailNotes.length) {
      bits.push(`${detailNotes.length} line${detailNotes.length === 1 ? "" : "s"} on how the reply was read`);
    }
    if (log) bits.push("the build log");
    const lists = [["Notes from the model", fromModel]].concat(byAuthor.map(([words, notes]) =>
      ["Notes " + words, notes])).filter(([, notes]) => notes.length).map(([label, notes]) => [
      h("p", { class: "sub-label" }, label),
      h("ul", { class: "setup-notes" }, notes.map((n) => h("li", null, noteLine(n))))]);
    return h("details", { class: "fold-details", id: "plan-notes-details" },
      h("summary", null, "Details", h("span", { class: "meta" }, ` · ${bits.join(" · ")}`)),
      lists,
      detailNotes.length ? [
        h("p", { class: "sub-label" }, "Build details ",
          h("span", { class: "meta" }, "how the reply was read, for debugging")),
        h("ul", { class: "setup-notes" }, detailNotes.map((n) => h("li", null, n.text || "")))] : null,
      log);
  }

  function renderBuildOutput(plan, where) {
    const meta = plan.meta || {};
    const source = document.getElementById("plan-source");
    if (source) source.replaceChildren(frag(sourceLine(plan, where)));
    const verify = document.getElementById("plan-verify-line");
    if (verify) verify.replaceChildren(frag(verifyLine(meta)));
    const body = document.getElementById("plan-output");
    if (!body) return;
    body.replaceChildren(frag(factsLine(plan),
      plan.unassigned_inputs && plan.unassigned_inputs.length
        ? h("p", { class: "body-line meta" },
            `Left unassigned: ${plan.unassigned_inputs.map(unassignedLine).join(", ")}`)
        : null,
      detailsFold(plan)));
  }

  // ---- What this rebuild changed ----------------------------
  // `meta.changes_since_previous` (atoo/plan_diff.py, kept by `build`):
  // one entry per strip that differs from the plan this one replaced,
  // graded INFO (something it is made from changed) or WARNING (nothing
  // did: the model rewrote it). Listed worst first, each a jump to its
  // row; the rows themselves carry an ADDED / CHANGED / MOVED chip, amber
  // when nobody asked for it (one meaning per colour: yellow is "check").

  const CHANGE_KIND = { channels: "channel", busses: "bus", outputs: "output" };
  let changeMarks = {};      // row id -> the strip's change
  let changesShownFor = null;  // the plan the fold's open state was set for

  function changesOf(plan) {
    const c = plan && plan.meta && plan.meta.changes_since_previous;
    return c && typeof c === "object" && Array.isArray(c.strips) ? c : null;
  }

  // The row a change is about: a channel by its slot (bank and number),
  // anything else by the longest name in its collection its label ends
  // with ("BUS 3 Keys Wedge" -> "Keys Wedge"). A removed strip has none.
  function changeRowId(plan, strip) {
    const kind = CHANGE_KIND[strip.collection];
    if (!kind || strip.kind === "removed") return null;
    const label = String(strip.label || "");
    if (kind === "channel" && Array.isArray(strip.slot)) {
      const hit = (plan.channels || []).find((c) => c && (c.bank || "ch") === strip.slot[0]
        && c.channel === strip.slot[1]);
      if (hit) return cardId(kind, hit.name);
    }
    const names = kind === "channel"
      ? (plan.channels || []).map((c) => c && c.name).filter(Boolean)
      : Object.keys(plan[strip.collection] || {});
    let best = null;
    names.forEach((name) => {
      if ((label === name || label.endsWith(" " + name)) && (!best || name.length > best.length)) best = name;
    });
    return best == null ? null : cardId(kind, best);
  }

  function changeMarksFor(plan) {
    const marks = {};
    const changes = changesOf(plan);
    if (!changes) return marks;
    changes.strips.forEach((strip) => {
      const id = changeRowId(plan, strip);
      if (id && !marks[id]) marks[id] = strip;
    });
    return marks;
  }

  function changeRowClass(id) {
    const strip = changeMarks[id];
    if (!strip) return "";
    return " row-changed" + (strip.severity === "WARNING" ? " row-unasked" : "");
  }

  const arrows = (text) => String(text || "").replace(/ -> /g, " → ");

  function renderChanges(plan) {
    const box = document.getElementById("sec-changes");
    if (!box) return;
    const changes = changesOf(plan);
    box.hidden = !changes;
    if (!changes) { box.replaceChildren(); return; }
    const counts = changes.counts || {};
    const strips = changes.strips;
    const unasked = Number(counts.unasked) || 0;
    const parts = ["added", "removed", "changed", "moved"]
      .filter((k) => counts[k]).map((k) => `${counts[k]} ${k}`);
    const aside = strips.length
      ? `${strips.length} strip${strips.length === 1 ? "" : "s"}: ${parts.join(", ")}`
      : "nothing changed";
    const items = strips.map((strip) => {
      const unaskedOne = strip.severity === "WARNING";
      const id = changeRowId(plan, strip);
      const name = id ? h("a", { href: "#" + id, class: "chg-link", "data-row": id }, strip.label)
        : h("b", null, strip.label);
      return h("li", null,
        h("span", { class: `sev ${unaskedOne ? "sev-warning" : "sev-info"}` }, unaskedOne ? "Warning" : "Info"),
        h("span", null, name, ": ", arrows(strip.summary || strip.kind),
          unaskedOne
            ? [h("br"), h("span", { class: "meta" }, "Nothing in the input list or the conventions about it " +
                "changed -- the model rewrote it. The plan may still be right; check it.")]
            : (strip.reason ? [" ", h("span", { class: "meta" }, `-- ${strip.reason}`)] : null)));
    });
    // Open when something was not asked for; folded otherwise. Set once
    // per plan, so a redraw (an edit in step 02) keeps the viewer's fold.
    const key = (plan.meta && plan.meta.generated_at) || "";
    const keepOpen = changesShownFor === key ? box.open : unasked > 0;
    box.replaceChildren(frag([
      h("summary", { class: "section-head" }, h("h3", null, "Changed since the last build"),
        unasked ? h("span", { class: "sev sev-warning" }, `${unasked} not asked for`) : null,
        h("span", { class: "push meta" }, aside)),
      strips.length ? h("ul", { class: "chg-list" }, items)
        : h("p", { class: "body-line meta" }, "Every strip matches ",
            h("code", null, changes.against || "plan.previous.json"), "."),
      (changes.notes || []).map((note) => h("p", { class: "chg-basis" },
        `${note.charAt(0).toUpperCase() + note.slice(1)}.`))]));
    box.open = keepOpen;
    changesShownFor = key;
    box.querySelectorAll(".chg-link").forEach((a) => {
      a.addEventListener("click", (ev) => {
        ev.preventDefault();
        if (SP_ && SP_.jumpTo) SP_.jumpTo({ mode: "build", target: "#" + a.dataset.row });
      });
    });
  }

  // ---- the tables, as blocks -------------------------------------------

  function blockHead(title, note, extra) {
    return h("div", { class: "block-head" }, h("h2", null, title),
      note ? h("span", { class: "notation" }, note) : null, extra);
  }

  function renderPlan(container, plan, display, busDisplay, outputDisplay) {
    // Step 04's input toolbar (shell.html, wired by shell.js) is parked
    // outside the container before it is redrawn and moved back into the
    // Channels block after, so its buttons and Save note survive.
    const toolbar = document.getElementById("plan-input-toolbar");
    const park = document.getElementById("plan-view");
    if (toolbar && park) park.appendChild(toolbar);
    changeMarks = changeMarksFor(plan);
    renderBuildOutput(plan, current);
    renderChanges(plan);
    renderApplyDifference();

    // Counted as Build output's line counts them: channels and aux apart,
    // stereo among the channels.
    const channels = plan.channels || [];
    const objs = channels.filter((c) => c && typeof c === "object");
    const aux = objs.filter((c) => c.bank === "aux").length;
    const strips = objs.length - aux;
    const stereo = objs.filter((c) => c.bank !== "aux" && isStereo(c)).length;
    const changedRows = Object.keys(changeMarks).filter((id) => id.indexOf("plan-channel-") === 0).length;
    const chNote = [`${strips} channel${strips === 1 ? "" : "s"}`]
      .concat(stereo ? [`${stereo} stereo`] : [])
      .concat(aux ? [`${aux} aux`] : [])
      .concat(changedRows ? [`${changedRows} changed since the last build`] : []).join(" · ");
    // The table's how-to-read-it note is pop-up help, the
    // same `.help-pop` as every other block of instructions on Build;
    // shell.js's delegated handler opens it.
    const help = h("span", { class: "help-pop" },
      h("button", { type: "button", class: "help-btn", "aria-label": "Help: reading the channel table",
                    "aria-expanded": "false", "aria-controls": "help-plan-table" }, "?"),
      h("span", { class: "help-popover", id: "help-plan-table", role: "note", hidden: true },
        "Ch is the channel the plan puts the input on, in the color it sets. The other columns are " +
        "the input list's own, every one editable: a blank cell's gray text is what the plan has there. " +
        "ST marks a stereo channel, on the first of its two input rows. ADDED, CHANGED or MOVED marks a " +
        "strip this build changed against the plan it replaced. The Findings column counts each row's " +
        "findings in the Findings panel; click a badge to find them there. Expand a row for its model, " +
        "preset and notes, and the plan's HPF / color / sends / where the name is actually written / " +
        "provenance."));
    // Built as elements: a block's head, then its box.
    const spacer = () => h("span", { class: "block-head-spacer" });
    const section = (id, ...inner) => h("section", { class: "panel box plan-table-section", id: id }, inner);
    const empty = (words) => h("div", { class: "sheet-note setup-dim" }, words);
    const blocks = [blockHead("Channels", chNote, help),
      section("plan-channels-block", h("div", { id: "plan-input-toolbar-slot" }),
        channelTable(plan, display || []))];

    // Busses and Mains and Matrix: the bus sheet. Editable where the Channels are --
    // the open show's own plan.json -- and Save sits on the first of the
    // two blocks; both write busses.csv.
    busSheet.editable = planIsBundlesHere();
    const busses = plan.busses || {};
    const busNames = Object.keys(busses);
    const sheetBusRows = busSheet.rows.filter((r) => busKindOf(r.label) === "bus").length;
    const outputs = plan.outputs || {};
    const outputNames = Object.keys(outputs);
    const sheetOutputRows = busSheet.rows.filter((r) => busKindOf(r.label) === "output").length;
    const sheetFile = busSheet.editable ? " · busses.csv" : "";
    let controlsShown = false;
    // An editable show always has the Busses block, so a show with none yet
    // can add one.
    if (busNames.length || sheetBusRows || busSheet.editable) {
      const mono = busNames.filter((n) => busses[n] && busses[n].mono === true).length;
      const st = busNames.filter((n) => busses[n] && busses[n].mono === false).length;
      const note = [String(Math.max(busNames.length, sheetBusRows))].concat(mono ? [`${mono} mono`] : [])
        .concat(st ? [`${st} stereo`] : []).join(" · ") + sheetFile;
      blocks.push(blockHead("Busses", note, [spacer(), busControls()]),
        section("plan-busses-block", busNoteBox(),
          busNames.length || sheetBusRows ? busTable(busses, busDisplay || {})
            : empty("No bus yet. Add a bus to start one."),
          addButton(busSheet.editable, "data-bus-add", "Add a bus")));
      controlsShown = true;
    }
    if (outputNames.length || sheetOutputRows) {
      const kinds = {};
      outputNames.forEach((n) => {
        const k = (outputs[n] && outputs[n].kind) || "other";
        kinds[k] = (kinds[k] || 0) + 1;
      });
      const note = [String(outputNames.length)]
        .concat(Object.keys(kinds).map((k) => `${kinds[k]} ${k}`)).join(" · ") + sheetFile;
      blocks.push(blockHead("Mains and Matrix", note, controlsShown ? null : [spacer(), busControls()]),
        section("plan-outputs-block",
          controlsShown ? h("div", { class: "sheet-note" }, busSheet.editable ? BUS_NOTE
            : "Read-only: " + busReadOnlyWhy()) : busNoteBox(),
          outputTable(outputs, outputDisplay || {})));
    }
    // Outputs: outputs.csv. Every patched output socket; a show
    // with no outputs.csv shows the plan's, and a Save writes the file.
    outSheet.editable = planIsBundlesHere();
    if (outSheet.rows.length || outSheet.editable) {
      const n = outSheet.rows.length;
      const lines = outRuns().length;
      const monitors = outSheet.rows.filter((r) => outMonitor(r.output) !== null).length;
      const sockets = n - monitors;
      blocks.push(blockHead("Outputs",
        `${sockets} socket${sockets === 1 ? "" : "s"}` +
        (monitors ? ` · ${monitors} monitor${monitors === 1 ? "" : "s"}` : "") +
        ` · ${lines} line${lines === 1 ? "" : "s"}` +
        `${outSheet.editable ? " · outputs.csv" : ""}`, [spacer(), outControls()]),
        section("plan-sockets-block", outNoteBox(),
          n ? outputsTable() : empty("No output socket is patched. Add a socket to send a split, a " +
            "recording feed or a bus to one."),
          addButton(outSheet.editable, "data-out-add", "Add a socket")));
    }
    // User signals and patches: user.csv. Shown once the show
    // has a slot in use, or can have one added here.
    userSheet.editable = planIsBundlesHere();
    if (userSheet.rows.length || userSheet.editable) {
      const n = userSheet.rows.length;
      blocks.push(blockHead("User signals and patches",
        `${n} slot${n === 1 ? "" : "s"}${userSheet.editable ? " · user.csv" : ""}`, [spacer(), userControls()]),
        section("plan-user-block", userNoteBox(),
          n ? userTable(plan) : empty("No USR slot in use. Add a slot to define a processed feed or a " +
            "user patch."),
          addButton(userSheet.editable, "data-user-add", "Add a slot")));
    }
    container.replaceChildren(frag(blocks));
    const slot = document.getElementById("plan-input-toolbar-slot");
    if (toolbar && slot) slot.appendChild(toolbar);
    restoreOpenRows();
    paintFindingBadges();
    paintFindingsSummary();
  }

  // ======================================================================
  // Build step 04: the controller. Everything below needs the shell.
  // ======================================================================

  const SP = window.Atoo;
  if (!SP) return;

  const startup = (() => {
    const tag = el("initial-shell");
    if (!tag) return {};
    try { return JSON.parse(tag.textContent) || {}; } catch (e) { return {}; }
  })();
  // Plan-note sources that are build details
  // (`finding_groups.DETAIL_NOTE_SOURCES`, in the startup data).
  const DETAIL_NOTE_SOURCES = new Set(startup.detail_note_sources || []);
  function isDetailNote(note) {
    return !!note && typeof note === "object" && DETAIL_NOTE_SOURCES.has(note.source);
  }

  let current = startup.plan || null;  // {path, plan, findings}
  // True from the moment a build starts until it ends: the plan on screen
  // is the one being replaced, so its findings stay off the dock even when
  // it is redrawn meanwhile (see `clearFindingsForBuild`).
  let holdPlanFindings = false;
  let run = startup.run || { state: "idle" };
  let pollTimer = null;
  // Stop was pressed and the request is in flight (see stopBuild).
  let stopping = false;

  const modelSelect = el("run-console-model");
  const modelNote = el("run-model-note");
  const critic = el("run-critic");
  const runBtn = el("run-build-btn");
  const runMessage = el("run-message");
  const runPanel = el("run-panel");
  const stopBtn = el("run-stop-btn");
  const planPathInput = el("plan-path");

  function showRunMessage(text) {
    runMessage.textContent = text || "";
    runMessage.hidden = !text;
  }

  // ---- the console model -------------------------------------------------
  // `build` refuses an unstated model, and so does this page
  // -- a Full's 8 local inputs and a Compact's 24 are the difference
  // between a patch that lands and one that cannot. What it WILL do is
  // start from the model the plan on screen was built for, and say so:
  // an inferred value that announces itself is one the engineer can see.
  (startup.console_models || []).forEach((model) => {
    const option = document.createElement("option");
    option.value = model.id;
    option.textContent = model.label + " (" + model.id + ")";
    modelSelect.appendChild(option);
    consoleNames[model.id] = model.label;
  });

  // ---- Options folds -----------------------------
  // First in the Plan block, and collapsible. Its summary names what is
  // chosen, so a closed fold still says which WING and whether the critic
  // runs. Open by default; the viewer's choice is kept (a private window
  // throws, and then it is simply open). A build opens it, since its
  // progress is drawn there.
  const OPTIONS_OPEN_KEY = "atoo.build.optionsOpen";
  const optionsFold = el("sec-options");
  if (optionsFold) {
    try {
      if (localStorage.getItem(OPTIONS_OPEN_KEY) === "0") optionsFold.open = false;
    } catch (e) { /* not kept */ }
    optionsFold.addEventListener("toggle", () => {
      try { localStorage.setItem(OPTIONS_OPEN_KEY, optionsFold.open ? "1" : "0"); } catch (e) { /* not kept */ }
    });
  }
  function openOptions() {
    if (optionsFold) optionsFold.open = true;
  }
  function renderOptionsAside() {
    const aside = el("options-aside");
    if (!aside) return;
    const model = modelSelect.value;
    aside.textContent = (model ? (consoleNames[model] || model) : "no console model chosen")
      + " · critic " + (critic.checked ? "on" : "off");
  }

  function seedConsoleModel() {
    const stated = current && current.plan && current.plan.meta && current.plan.meta.console_model;
    if (stated && !modelSelect.value && modelSelect.querySelector('option[value="' + CSS.escape(stated) + '"]')) {
      modelSelect.value = stated;
      modelNote.textContent = "Chosen from the plan on screen (meta.console_model) -- "
        + "change it if this desk is a different WING.";
      modelNote.hidden = false;
    }
  }
  modelSelect.addEventListener("change", () => { modelNote.hidden = true; });

  function commandPreview() {
    const bundle = SP.bundle();
    const parts = ["atoo build --show", bundle ? bundle.name + "/" : "<bundle>"];
    parts.push("--console-model", modelSelect.value || "<model>");
    if (critic.checked) parts.push("--critic");
    el("run-command").textContent = parts.join(" ");
    renderOptionsAside();
  }
  modelSelect.addEventListener("change", commandPreview);
  critic.addEventListener("change", commandPreview);

  // ---- the plan tile and the plan ----------------------------------------

  // A build is a model call: with none set up, Build plan and both Rebuilds
  // are locked, saying why -- a build that cannot run must not be pressed
  // (`build_model`, from the Build payload).
  function buildModelWhy() {
    const sources = SP.buildSources ? SP.buildSources() : null;
    const model = sources && sources.build_model;
    if (!model || model.ready !== false) return "";
    return "a build needs a model, and none is set up here (" +
      (model.why || "no model configured") + ")";
  }

  function renderPlanTile() {
    const badge = el("badge-plan");
    const hint = el("hint-plan");
    const bundle = SP.bundle();
    const states = {
      running: ["Building…", "is-live"],
      failed: ["Failed", "is-err"],
    };
    let label = current ? ["Loaded", "is-ok"] : ["Not built", ""];
    if (states[run.state]) label = states[run.state];
    else if (planIsStale()) label = ["Stale", "is-warn"];
    else if (run.state === "done" && current) label = ["Built", "is-ok"];
    badge.textContent = label[0];
    badge.className = "state" + (label[1] ? " " + label[1] : "");
    badge.title = planIsStale() ? staleReasons().join(" ") : "";
    hint.textContent = bundle ? bundle.name + "/plan.json" : "no show bundle open";
    hint.title = (current && current.path) || "";
    // A show that has a plan rebuilds it. On a captured show
    // Save, Patch and Keep are the main actions, so Rebuild Plan steps back
    // to a secondary button, and asks before it runs (`buildAsking`).
    const captured = isCapturedPlan();
    runBtn.textContent = current ? "Rebuild Plan" : "Build plan";
    // While rows wait to be built, Build Changes is the block's one primary
    // button, and Rebuild Plan steps back too.
    const changesLead = !!(current && (changesState.rows || []).length);
    runBtn.classList.toggle("btn-primary", !captured && !changesLead);
    runBtn.classList.toggle("btn-secondary", captured || changesLead);
    const noModel = buildModelWhy();
    runBtn.disabled = run.state === "running" || !bundle || !!bundle.demo || SP.isStale()
      || !!noModel;
    // A locked control says why, in words.
    const lock = el("run-build-lock");
    if (lock) {
      const why = run.state === "running" ? "a build is running"
        : !bundle ? "open or create a show first"
        : bundle.demo ? "the Demo show is read-only"
        : SP.isStale() ? "this page is out of date; reload it"
        : noModel ? noModel : "";
      lock.textContent = why;
      lock.hidden = !why;
    }
    renderFreshness();
  }

  // ---- the plan is older than its inputs -------------------
  // `plan_freshness` rides in the Build payload (shell.js re-reads it on
  // every Save, on a file changed in another program, and after a build):
  // for the bundle's plan.json, by content -- the sha256s the plan
  // recorded against the files as they are now. "stale" names each file
  // that changed and offers Rebuild; "unknown" is a plan too old to have
  // recorded one, and says so without calling it stale.

  function freshness() {
    const f = SP.planFreshness ? SP.planFreshness() : null;
    // Only about the bundle's own plan.json: a plan opened from somewhere
    // else by path is not what these three files built.
    if (!f || !current || !f.plan_path || f.plan_path !== current.path) return null;
    return f;
  }

  // Is the plan on screen the one this bundle's input list built? Only
  // then are step 04's Input cells that list's rows, and editable.
  function planIsBundles() {
    return !!freshness();
  }

  function planIsStale() {
    const f = freshness();
    return !!(f && f.state === "stale");
  }

  function staleReasons() {
    const f = freshness();
    return ((f && f.reasons) || []).map((reason) => reason.message);
  }

  function renderFreshness() {
    const f = freshness();
    const box = el("plan-stale-reason");
    const list = el("plan-stale-list");
    const title = el("plan-stale-title");
    const rebuild = el("plan-rebuild-btn");
    const running = run.state === "running";
    const stalePlan = !!(f && f.state === "stale");
    const unknown = !!(f && f.state === "unknown");
    if (box && list && title) {
      box.hidden = !(stalePlan || unknown) || running;
      box.classList.toggle("is-unknown", unknown);
      title.textContent = stalePlan
        ? "This plan is stale -- its inputs changed after it was built."
        : "Can't tell whether this plan is current.";
      list.textContent = "";
      (stalePlan ? f.reasons : (f ? f.unknown : [])).forEach((reason) => {
        const li = document.createElement("li");
        li.textContent = reason.message;
        list.appendChild(li);
      });
    }
    // Build output's state, on the right of its heading:
    // one state tag -- green Plan current, yellow Stale, grey Can't tell
    // or Building. A plan opened from outside the bundle has none.
    const tag = el("plan-state-tag");
    if (tag) {
      const state = running ? ["Building", "is-live"]
        : stalePlan ? ["Stale", "is-warn"]
        : unknown ? ["Can't tell", ""]
        : (f && f.state === "current") ? ["Plan current", "is-ok"] : null;
      tag.hidden = !state || !current;
      if (state) {
        tag.textContent = state[0];
        tag.className = "state" + (state[1] ? " " + state[1] : "");
      }
    }
    if (rebuild) {
      rebuild.textContent = stalePlan ? "Rebuild Plan" : "Rebuild to record it";
      rebuild.disabled = running || !SP.bundle() || SP.isStale() || !!buildModelWhy();
      rebuild.title = buildModelWhy();
    }
    // The status line's plan badge beside a Rebuild button, on the tile.
    // It says only what the tile's own badge does not: a stale plan or a build under way is already the tile's
    // **Stale** or **Building…**, and one word said twice on one tile
    // read as two different states (the old status-line wording).
    const badge = el("status-plan-badge");
    const sep = el("status-plan-sep");
    const statusRebuild = el("status-rebuild-btn");
    if (badge && sep) {
      const shown = !running && !!(current && f) && f.state !== "stale";
      badge.hidden = sep.hidden = !shown;
      if (shown) {
        const words = { unknown: ["Plan: can't tell", ""],
                        current: ["Plan current", "is-ok"] }[f.state] || ["Plan", ""];
        badge.textContent = words[0];
        badge.className = "state" + (words[1] ? " " + words[1] : "");
        badge.title = "";
      }
    }
    if (statusRebuild) {
      statusRebuild.hidden = !stalePlan || running;
      statusRebuild.disabled = !SP.bundle() || SP.isStale() || !!buildModelWhy();
      statusRebuild.title = buildModelWhy();
    }
    renderApplyDifference();
  }

  // ---- Build Changes ----------------------------------------
  // The third compile beside Save and Rebuild Plan: the conventions applied,
  // with the model, to the rows a Save placed or edited and no build has
  // worked (`GET /api/build/changes`). The preview runs as a build does, on
  // the build's own runner -- its progress and Stop are the run panel above
  // -- and comes back as four parts, or a refusal. Keep writes plan.json and
  // the sheet cells that follow; Apply the difference writes the desk after.
  // Whether the engineer closed the standing preview (it stays the server's
  // until the next one), and what the last Keep said.
  let changesDismissed = false;
  let changesKept = null;

  async function loadBuildChanges() {
    try {
      const r = await fetch("/api/build/changes");
      if (r.ok) changesState = await r.json();
    } catch (e) {
      /* the cards wait for it */
    }
    renderCompile();
    paintSavedRows();
  }

  function compileShown() {
    return !!(current && current.plan && planIsBundlesHere());
  }

  function plural(n, one, many) {
    return n + " " + (n === 1 ? one : (many || one + "s"));
  }

  function renderCompile() {
    const section = el("sec-compile");
    if (!section) return;
    section.hidden = !compileShown();
    if (section.hidden) return;
    const rows = changesState.rows || [];
    const running = run.state === "running";
    const preview = changesState.preview && !changesDismissed ? changesState.preview : null;
    el("bc-card").classList.toggle("is-lead", rows.length > 0);
    el("bc-btn").classList.toggle("btn-primary", rows.length > 0);
    el("bc-btn").classList.toggle("btn-secondary", !rows.length);
    // Rebuild Plan here is Options' own button, locked the same way.
    const rebuildCard = el("bc-rebuild-btn");
    rebuildCard.disabled = runBtn.disabled;
    rebuildCard.title = runBtn.disabled ? (el("run-build-lock").textContent || runBtn.title) : "";
    const button = el("bc-btn");
    button.replaceChildren("Build Changes",
      h("span", { class: "count" }, rows.length ? plural(rows.length, "row") : "nothing to build"));
    button.disabled = !rows.length || running || SP.isStale() || !changesState.model_ready
      || !!(preview && !preview.refused);
    button.title = !rows.length ? "No row is saved, not built."
      : !changesState.model_ready ? (changesState.model_why || "No model is set up.")
        : running ? "A build is running." : "Build the rows saved, not built.";
    const pending = el("bc-pending");
    pending.hidden = !rows.length;
    if (rows.length) {
      const bySheet = {};
      rows.forEach((r) => { (bySheet[r.sheet] = bySheet[r.sheet] || []).push(r); });
      const parts = [h("span", { class: "state is-warn" }, plural(rows.length, "row") + " saved, not built")];
      Object.keys(bySheet).forEach((sheet, i) => {
        parts.push(i ? " · " : " ", h("b", null, sheet), " ",
          bySheet[sheet].map((r) => r.label + (r.edited && r.edited.length
            ? ` (${r.edited.join(", ")} edited)` : "")).join(", "));
      });
      parts.push(". ", h("button", { type: "button", class: "link-btn", "data-bc-show": true },
        "Show in the tables"));
      if (isCapturedPlan()) {
        // The mockup's captured show: Build Changes leaves the plan as the desk
        // had it everywhere else; Rebuild Plan would not.
        parts.push(h("span", { class: "meta" }, " This plan was read from the desk: Build Changes " +
          "keeps it so, and only these rows and what they spill into change. Rebuild Plan asks first."));
      }
      pending.replaceChildren(...parts);
    }
    renderChangesPreview(preview);
  }

  function bcStep(n, title, tag, ...body) {
    return h("div", { class: "bc-step" },
      h("div", { class: "bc-step-head" }, h("span", { class: "bc-step-n" }, String(n)),
        h("h4", null, title), tag), body);
  }

  function bcLines(items) {
    return h("ul", { class: "bc-lines" }, items);
  }

  function renderChangesPreview(preview) {
    const box = el("bc-preview");
    const kept = changesKept;
    box.hidden = !preview && !kept;
    if (box.hidden) { box.replaceChildren(); return; }
    if (!preview) {
      // Kept: what it wrote, and the way back or on to the desk.
      box.replaceChildren(
        h("div", { class: "bc-head" }, h("h3", null, "Build Changes"),
          h("span", { class: "state is-ok" }, "Kept")),
        h("p", { class: "bc-done", role: "status" }, kept.message),
        h("div", { class: "bc-way-back" },
          h("span", null, "Back out puts the plan from before this Build Changes back (",
            h("code", null, "plan.previous.json"), ")."),
          h("span", { class: "bc-actions" },
            h("button", { type: "button", class: "btn btn-secondary btn-sm", "data-bc-back-out": true },
              "Back out"),
            h("button", { type: "button", class: "btn btn-primary btn-sm", "data-bc-apply": true },
              "Apply the difference →"))));
      return;
    }
    const refused = !!preview.refused;
    const rows = preview.rows || [];
    const added = preview.added || [];
    const spill = preview.spillover || [];
    const notes = (preview.notes || []).filter((n) => !/^(conventions|instructions):/.test(n));
    const head = h("div", { class: "bc-head" }, h("h3", null, "Build Changes"),
      refused ? h("span", { class: "state is-err" }, "Refused · nothing written")
        : h("span", { class: "state" }, "Preview · writes nothing yet"),
      h("span", { class: "push meta" }, "reads the plan, the sheets, your conventions and " +
        "instructions.md · no desk needed"));
    const parts = [head,
      bcStep(1, "From the sheets: " + plural(rows.length, "row") + " saved, not built", null,
        bcLines(rows.map((r) => h("li", null, h("span", { class: "bc-what" }, r.label), " ",
          h("span", { class: "meta" }, `${r.sheet}: ${r.says}`))))),
      bcStep(2, "What your conventions add to them",
        notes.length ? h("span", { class: "state" }, plural(notes.length, "note")) : null,
        bcLines(added.length ? added.map((g) => h("li", null,
          h("span", { class: "bc-what" }, g.labels.join(", ")), " ",
          h("span", { class: "bc-new" }, g.values.join("; "))))
          : [h("li", null, h("span", { class: "meta" }, "Nothing: the conventions add nothing to these rows."))]),
        notes.length ? h("details", { class: "bc-notes" }, h("summary", null, "Why, in the model's and the code's words"),
          bcLines(notes.map((n) => h("li", { class: "bc-quote" }, n)))) : null),
      bcStep(3, "Spillover: what changes outside those rows",
        refused ? h("span", { class: "state is-err" }, "Refused")
          : h("span", { class: "state is-info" }, plural(spill.length, "object") + " · nothing moves"),
        spill.length ? bcLines(spill.map((s) => h("li", null, h("span", { class: "bc-what" }, s.label), " ",
          h("span", { class: "bc-new" }, s.text)))) : null,
        refused
          ? h("div", { class: "bc-refusal", role: "alert" },
            h("p", null, h("b", null, "Refused: nothing is written. "), (preview.refusals || []).join(" ")),
            (preview.ways_out || []).map((w) => h("p", null, w)))
          : h("p", { class: "meta" }, "No strip is renumbered, no socket changes, and no row you did " +
            "not save is rebuilt."))];
    if (refused) {
      parts.push(h("div", { class: "bc-actions" },
        h("button", { type: "button", class: "btn btn-secondary", "data-bc-close": true }, "Close"),
        h("span", { class: "meta" }, "Nothing was written. Fill the cell the refusal names, or use Rebuild Plan.")));
    } else {
      const sheets = preview.sheets || {};
      const sheetLines = Object.keys(sheets).flatMap((s) => sheets[s].map((line) =>
        h("div", null, h("code", null, s), " ", line)));
      const pf = preview.preflight || {};
      const cells = Object.values(sheets).reduce((n, l) => n + l.length, 0);
      parts.push(bcStep(4, "What it writes", null, h("div", { class: "bc-writes" },
        h("span", { class: "bc-k" }, "plan.json"), h("span", null, (preview.plan || []).join("; ") || "nothing"),
        h("span", { class: "bc-k" }, "the sheets"),
        h("span", null, sheetLines.length ? sheetLines : "no cell changes",
          (preview.plan_only || []).length
            ? h("div", { class: "meta" }, `A blank cell stays blank: ${plural(preview.plan_only.length, "value")} ` +
              "go into plan.json only, and a rebuild decides them again.") : null),
        h("span", { class: "bc-k" }, "the desk"),
        h("span", null, "Nothing. Afterwards, ", h("b", null, "Apply the difference"),
          " writes it, after Apply's own preview."),
        h("span", { class: "bc-k" }, "findings"),
        h("span", null, "Pre-flight: ",
          h("span", { class: `state ${pf.error ? "is-err" : pf.warning ? "is-warn" : "is-ok"}` },
            `${plural(pf.error || 0, "error")} · ${plural(pf.warning || 0, "warning")}`),
          " ", h("span", { class: "state" }, plural(pf.info || 0, "note"))))),
        h("div", { class: "bc-actions" },
          h("button", { type: "button", class: "btn btn-primary", "data-bc-keep": true,
                        disabled: SP.isStale() }, "Keep in plan.json"),
          h("button", { type: "button", class: "btn btn-secondary", "data-bc-cancel": true }, "Cancel")),
        h("p", { class: "meta" }, `Keep writes plan.json${cells ? ` and ${plural(cells, "sheet cell")}` : ""}, ` +
          "and keeps the plan it replaces as ", h("code", null, "plan.previous.json"),
          ". Nothing is written to the desk."));
    }
    box.replaceChildren(...parts);
  }

  function bcMessage(text) {
    const line = el("bc-message");
    line.textContent = text || "";
    line.hidden = !text;
  }

  async function startBuildChanges() {
    bcMessage("");
    changesKept = null;
    changesDismissed = false;
    let data;
    try {
      const r = await fetch("/api/build/changes/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_bundle: SP.bundle() ? SP.bundle().directory : null }),
      });
      data = await r.json();
      if (!r.ok) { bcMessage(data.error || "Build Changes did not start."); return; }
    } catch (e) {
      bcMessage(String(e));
      return;
    }
    changesState.preview = null;
    run = data;
    renderRun();
    renderCompile();
    if (!pollTimer) poll();
  }

  async function keepBuildChanges() {
    const preview = changesState.preview;
    if (!preview || !preview.id) return;
    bcMessage("");
    let data;
    try {
      const r = await fetch("/api/build/changes/keep", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: preview.id,
                               expected_bundle: SP.bundle() ? SP.bundle().directory : null }),
      });
      data = await r.json();
      if (!r.ok) { bcMessage(data.error || "Nothing was kept."); return; }
    } catch (e) {
      bcMessage(String(e));
      return;
    }
    changesKept = { message: `Built ${plural(preview.rows.length, "row")} into plan.json: ` +
      `${(data.written || []).join(" and ")} written. ` + (data.stale_reason
        ? `The ${data.stale_reason}.` : "The plan is current; its findings are in Findings.") };
    changesState = Object.assign(changesState, { rows: data.rows || [], preview: null });
    // plan.json and the sheets changed: step 04 reads them again, Apply's
    // pre-flight too, as after a Keep this in the show.
    if (SP.sheetsChanged) await SP.sheetsChanged();
    else await fetchPlan();
    renderCompile();
  }

  el("sec-compile").addEventListener("click", (ev) => {
    const t = ev.target;
    if (t.closest("#bc-btn")) { startBuildChanges(); return; }
    if (t.closest("#bc-rebuild-btn")) { rebuild(); return; }
    if (t.closest("[data-bc-keep]")) { keepBuildChanges(); return; }
    if (t.closest("[data-bc-cancel]") || t.closest("[data-bc-close]")) {
      changesDismissed = true;
      renderCompile();
      return;
    }
    if (t.closest("[data-bc-back-out]")) { el("plan-back-out-btn").click(); return; }
    if (t.closest("[data-bc-apply]")) { if (SP.applyTheDifference) SP.applyTheDifference(); return; }
    if (t.closest("[data-bc-show]")) {
      const first = [...savedRowIds][0];
      if (first && SP_ && SP_.jumpTo) SP_.jumpTo({ mode: "build", target: "#" + first });
    }
  });

  // The rows saved, not built, in the tables: tinted, and tagged in their
  // Findings cell (`paintFindingBadges` keeps the tag through its redraws).
  function paintSavedRows() {
    const plan = current && current.plan;
    savedRowIds = new Set(plan ? (changesState.rows || []).map((r) => changeRowId(plan, r))
      .filter(Boolean) : []);
    paintFindingBadges();
  }

  // ---- Apply the difference ----------------------------------------------
  // After a rebuild that changed something, a line in Build output with the
  // shortcut to Apply: Full build chosen and the preview already run, so the
  // next thing read is how many addresses will change. A Full build writes
  // only the addresses where the desk differs from the plan, so this is not
  // a second way to write; it is the first step of the same one. Shown only
  // for the bundle's own plan while it is current: a stale plan is rebuilt
  // first, and a plan opened from somewhere else is not what Apply writes.
  function renderApplyDifference() {
    renderBackOut();
    const box = el("plan-apply-diff");
    if (!box) return;
    const f = freshness();
    const changes = changesOf(current && current.plan);
    const n = changes ? changes.strips.length : 0;
    const show = !!(n && f && f.state === "current" && run.state !== "running" && SP.bundle());
    box.hidden = !show;
    if (!show) return;
    el("plan-apply-diff-text").textContent = n + (n === 1 ? " strip differs" : " strips differ") +
      " from the last build. A full build writes only what differs; this opens Apply with the preview run.";
    el("plan-apply-diff-btn").disabled = SP.isStale();
  }

  el("plan-apply-diff-btn").addEventListener("click", () => {
    if (SP.applyTheDifference) SP.applyTheDifference();
  });

  // ---- Back out ---------------------------------------------
  // plan.previous.json is the plan the last Save, Keep or build replaced.
  // Back out puts it back, one step, and leaves the sheets as they are. The
  // first press says what it will do; the second does it. Build Changes
  //  writes plan.json through `plan_history.write_plan` too, so
  // this is its way back with no more here.
  // `done`: backed out, until the build payload says plan.previous.json is
  // gone (it is fetched again after the page's plan).
  let backOut = { armed: false, said: "", had: false, done: false };
  const BACK_OUT_LINE = "plan.previous.json holds the plan the last Save, Keep or build replaced.";

  function renderBackOut() {
    const box = el("plan-back-out");
    if (!box) return;
    const sources = SP.buildSources ? SP.buildSources() : null;
    const previous = !!(sources && sources.plan_previous);
    if (backOut.done && !previous) backOut.done = false;
    const has = previous && !backOut.done && run.state !== "running";
    // A new Save or Keep gave it something to back out to again: what the
    // last Back out said is old news.
    if (has && !backOut.had) backOut.said = "";
    backOut.had = has;
    box.hidden = !has && !backOut.said;
    if (box.hidden) return;
    const button = el("plan-back-out-btn");
    button.hidden = !has;
    button.textContent = backOut.armed ? "Back out: yes" : "Back out";
    el("plan-back-out-text").textContent = backOut.said ||
      (backOut.armed
        ? "Back out puts that plan back as plan.json, and the plan now in plan.json is not " +
          "kept. The sheets stay as they are. Press again to back out."
        : BACK_OUT_LINE);
  }

  el("plan-back-out-btn").addEventListener("click", async () => {
    if (!backOut.armed) {
      backOut = { armed: true, said: "", had: backOut.had, done: false };
      renderBackOut();
      return;
    }
    backOut = { armed: false, said: "", had: true, done: false };
    try {
      const r = await fetch("/api/build/plan/back-out", {
        method: "POST", headers: { "Content-Type": "application/json" },
        // The show this page shows: refused if the server has another.
        body: JSON.stringify({ expected_bundle: SP.bundle() ? SP.bundle().directory : null }),
      });
      const data = await r.json();
      backOut.said = r.ok ? data.message : (data.error || "Nothing was backed out.");
      backOut.done = r.ok;
    } catch (e) {
      backOut.said = String(e);
    }
    if (SP.sheetsChanged) await SP.sheetsChanged();
    renderBackOut();
  });

  // Rebuild is Build plan, from wherever the Stale badge is: the same
  // `POST /api/build/run`, with the model and critic choice step 04 holds.
  function rebuild() {
    SP.activateMode("build");
    if (SP.activateStep) SP.activateStep("plan");
    buildAsking();
  }

  // A captured show's plan was read from the desk, and a
  // build replaces it: Rebuild Plan asks first, with Cancel focused, naming
  // by strip what only the plan holds and the rebuild discards (`rebuild_discards` in the Build payload) and that the next full Apply
  // resets the desk. A built plan rebuilds at once, as before: its facts
  // come from the conventions, and a rebuild derives them again.
  const capturedBuild = el("captured-build-dialog");
  function isCapturedPlan() {
    const meta = (current && current.plan && current.plan.meta) || {};
    return meta.made_from === "desk" || meta.made_from === "snap";
  }
  function renderDiscards() {
    const sources = SP.buildSources ? SP.buildSources() : null;
    const lines = (sources && sources.rebuild_discards) || [];
    const list = el("captured-build-discards");
    const head = el("captured-build-discards-head");
    if (!list || !head) return;
    list.textContent = "";
    lines.forEach((line) => {
      const li = document.createElement("li");
      li.textContent = line;
      list.appendChild(li);
    });
    list.hidden = head.hidden = !lines.length;
  }
  function buildAsking() {
    if (!isCapturedPlan() || !capturedBuild || typeof capturedBuild.showModal !== "function") {
      startBuild();
      return;
    }
    renderDiscards();
    capturedBuild.showModal();
    el("captured-build-cancel").focus();
  }
  if (capturedBuild) {
    el("captured-build-cancel").addEventListener("click", () => capturedBuild.close());
    el("captured-build-continue").addEventListener("click", () => {
      capturedBuild.close();
      startBuild();
    });
  }

  // Step 04's Input cells are step 02's editor (`SP.inputEditor`): the
  // same rows, the same unsaved state, the same Save to input.csv -- and
  // after it, the same Stale badge. Where there is no such list to edit
  // (a plan opened from elsewhere, or no bundle), they are the plan's own
  // record of its inputs, read-only, and say so.
  function renderInputToolbar() {
    const table = el("plan-channels-table");
    const editable = !!(table && table.dataset.editable === "1");
    const mode = el("plan-input-mode");
    if (mode) {
      // The maintainer's words (mockup revision 3).
      mode.textContent = editable
        ? "Save writes the input.csv file and updates the build plan."
        : (SP.bundle() && SP.bundle().demo
          ? "Read-only: the demo show cannot be edited -- the inputs are shown as the "
            + "plan recorded them."
          : current && current.path && !planIsBundles() && SP.bundle()
          ? "Read-only: this plan is not the open bundle's plan.json, so its inputs are "
            + "shown as the plan recorded them."
          : "Read-only: there is no input list to edit -- the inputs are shown as the "
            + "plan recorded them.");
    }
    const link = el("plan-input-edit-link");
    if (link) link.hidden = editable || !SP.bundle() || !!(SP.bundle() && SP.bundle().demo);
    const dirty = editable && SP.inputEditor && SP.inputEditor.dirty();
    // Hidden until there is something to save as the bus
    // sheet's Save is, and only where these cells are the editable list.
    ["plan-input-save-btn", "plan-input-discard-btn"].forEach((id) => {
      const node = el(id);
      if (node) node.hidden = !editable || !dirty;
    });
    const badge = el("plan-input-dirty-badge");
    if (badge) badge.hidden = !dirty;
    const save = el("plan-input-save-btn");
    if (save) {
      save.disabled = !dirty || SP.isStale() || inputRefusals.length > 0 || SP.inputEditor.saving();
      save.title = inputRefusals.length
        ? `Save is locked: ${inputRefusals.length} cell(s) cannot work on the desk -- see the list above the table.`
        : "Save input.csv";
    }
    paintInputRefusals();
    const discard = el("plan-input-discard-btn");
    if (discard) discard.disabled = !dirty;
  }

  // ---- what a Save would refuse, before it is pressed ----------------------
  // `POST /api/build/sheets/check` lays the unsaved sheet onto the plan and
  // says what cannot work on the desk, with nothing written. A refused cell
  // is red, its reason under its row, and Save is locked with the reason.

  let inputRefusals = [];
  let inputCheckTimer = null;
  let busCheckTimer = null;

  async function checkSheet(sheet, rows) {
    try {
      const r = await fetch("/api/build/sheets/check", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sheet: sheet, rows: rows,
                               expected_bundle: SP.bundle() ? SP.bundle().directory : null }),
      });
      if (!r.ok) return null;
      return await r.json();
    } catch (e) {
      return null;
    }
  }

  function scheduleInputCheck() {
    clearTimeout(inputCheckTimer);
    if (!SP.inputEditor || !SP.inputEditor.collect || !planIsBundlesHere()) return;
    if (!SP.inputEditor.dirty()) {
      inputRefusals = [];
      renderInputToolbar();
      return;
    }
    inputCheckTimer = setTimeout(async () => {
      const data = await checkSheet("input_list", SP.inputEditor.collect());
      if (!data) return;
      inputRefusals = data.refusals || [];
      renderInputToolbar();
    }, 400);
  }

  function paintInputRefusals() {
    const slot = el("plan-input-refusals");
    if (slot) {
      slot.hidden = !inputRefusals.length;
      slot.replaceChildren(...(inputRefusals.length
        ? [h("strong", null, "Save is locked:"), " ", ...inputRefusals.map((r) => h("div", null, r.text))]
        : []));
    }
    document.querySelectorAll("#plan-channels-table tr.row-refused").forEach((tr) => tr.classList.remove("row-refused"));
    document.querySelectorAll("#plan-channels-table .is-refused").forEach((n) => n.classList.remove("is-refused"));
    inputRefusals.forEach((r) => {
      // "row 7 (Kick 2)" or "CH 4 (Acoustic L)": the input's name.
      const m = /\(([^)]*)\)\s*$/.exec(r.row || "");
      const name = m ? m[1] : r.row;
      document.querySelectorAll("#plan-channels-table tr.row-primary").forEach((tr) => {
        const box = tr.querySelector('[data-input-col="name"]');
        if (!box || box.value !== name) return;
        tr.classList.add("row-refused");
        const cell = r.column && tr.querySelector(`[data-input-col="${r.column}"]`);
        if (cell) cell.classList.add("is-refused");
      });
    });
  }

  function scheduleBusCheck() {
    clearTimeout(busCheckTimer);
    busCheckTimer = setTimeout(async () => {
      const data = await checkSheet("bus_sheet", busSaveRows());
      if (!data) return;
      busSheet.refusals = (data.refusals || []).filter((r) => r.sheet === "busses.csv");
      redrawTables();
    }, 400);
  }

  // ---- the bus sheet's editor ----------------------------------------------

  async function loadBusSheet() {
    if (!SP.bundle()) {
      loadBusSheetPayload({ bus_sheet: null, derived: [] });
      busSheet.loaded = false;
      return;
    }
    try {
      const r = await fetch("/api/build/bus-sheet");
      if (r.ok) loadBusSheetPayload(await r.json());
    } catch (e) {
      /* the tables draw from the plan alone until it answers */
    }
  }

  // One cell edited: kept in the editor (a redraw keeps it), marked, and
  // checked. The table is not redrawn under the cursor.
  function editBusCell(input) {
    const row = busRow(input.dataset.busRow);
    if (!row) return;
    row.values[input.dataset.busCol] = input.value;
    busSheet.dirty = busDirty();
    busSheet.note = "";
    input.classList.toggle("is-edited", busCellEdited(row, input.dataset.busCol));
    paintBusControls();
    scheduleBusCheck();
  }

  // Remove row: the row says OFF in its Name and nothing else, which Save
  // carries out (see REMOVED). A plan object the file has no row for gains
  // one, as an edited cell gives it.
  function removeBusRow(label) {
    let row = busRow(label);
    // A bus added since the sheet was read just goes.
    if (row && row.added) {
      busSheet.rows = busSheet.rows.filter((r) => r !== row);
      busSheet.dirty = busDirty();
      busSheet.note = "";
      redrawTables();
      scheduleBusCheck();
      return;
    }
    if (!row) {
      row = { label: label, line: null, values: { bus: label }, original: { bus: label } };
      busSheet.rows.push(row);
    }
    const values = { bus: row.values.bus || label, name: REMOVED };
    BUS_ROW_COLS.concat(busDetailCols()).forEach((col) => {
      if (col !== "name" && col !== "outputs") values[col] = "";
    });
    if ("outputs" in row.original) values.outputs = "";
    row.values = values;
    busSheet.dirty = true;
    busSheet.note = "";
    redrawTables();
    scheduleBusCheck();
  }

  function busDirty() {
    return busSheet.rows.some((r) => r.added || Object.keys(Object.assign({}, r.values, r.original))
      .some((c) => (r.values[c] || "") !== (r.original[c] || "")));
  }

  // Add a bus: a new row on the next bus number no row and no plan bus has,
  // ready for its name. Save adds it to busses.csv and the plan; what code
  // chooses for it (its width) is said at INFO.
  function addBusRow() {
    const taken = new Set(busSheet.rows.map((r) => r.label).concat(busSheet.derived.map((d) => d.bus))
      .map((label) => { const m = /^Bus (\d+)$/.exec(label); return m ? Number(m[1]) : null; }));
    let n = 1;
    while (taken.has(n) && n <= BUS_CAPACITY) n += 1;
    if (n > BUS_CAPACITY) {
      busSheet.note = `Every one of the desk's ${BUS_CAPACITY} busses is in use: remove one to add another.`;
      busSheet.noteKind = "error";
      redrawTables();
      return;
    }
    const label = `Bus ${n}`;
    busSheet.rows.push({ label: label, line: null, values: { bus: label }, original: { bus: label },
      added: true });
    busSheet.dirty = true;
    busSheet.note = "";
    redrawTables();
    const box = document.querySelector(
      `#plan-render [data-bus-row="${CSS.escape(label)}"][data-bus-col="name"], ` +
      `#desk-sheets-render [data-bus-row="${CSS.escape(label)}"][data-bus-col="name"]`);
    if (box) box.focus();
    scheduleBusCheck();
  }

  function paintBusControls() {
    document.querySelectorAll(".bus-dirty-badge").forEach((n) => { n.hidden = !busSheet.dirty; });
    document.querySelectorAll("[data-bus-discard]").forEach((n) => { n.hidden = !busSheet.dirty; });
    document.querySelectorAll("[data-bus-save]").forEach((n) => {
      n.hidden = !(busSheet.dirty || busSheet.behind);
      n.disabled = busSheet.refusals.length > 0 || !!busSheet.saving || SP.isStale();
    });
  }

  // The sheet as Save sends it: every row the file has, in its order, whole;
  // and a row for each plan object the file has no row for, when a cell of
  // it was filled in, before the first file row that comes after it on the
  // desk -- so Bus 7 is written between Bus 6 and Bus 8.
  function busSaveRows() {
    const kept = busSheet.rows.filter((r) => r.line != null).sort((a, b) => a.line - b.line)
      .map((r) => ({ line: r.line, values: Object.assign({}, r.values), label: r.label }));
    busSheet.rows.filter((r) => r.line == null && (r.added || Object.keys(r.values)
      .some((c) => c !== "bus" && String(r.values[c] || "").trim())))
      .sort((a, b) => deskOrder(a.label) - deskOrder(b.label))
      .forEach((r) => {
        const row = { line: null, values: Object.assign({}, r.values, { bus: r.label }), label: r.label };
        const at = kept.findIndex((k) => deskOrder(k.label) > deskOrder(r.label));
        kept.splice(at < 0 ? kept.length : at, 0, row);
      });
    return kept.map(({ line, values }) => ({ line: line, values: values }));
  }

  // Where a bus-sheet label sits on the desk: busses by number, then Mains,
  // then Matrices; a label that is none of them goes last.
  function deskOrder(label) {
    const m = /^(Bus|Main|Matrix) (\d+)$/.exec(label || "");
    return m ? { Bus: 0, Main: 1, Matrix: 2 }[m[1]] * 1000 + Number(m[2]) : 9000;
  }

  function savedNote(data, typedSince) {
    return (data.message || "Saved.") + (typedSince ? " What you typed since is not saved yet." : "");
  }

  // One Save at a time (audit L128): its button is disabled until the
  // server answers, so a double-click sends one request, not a second that
  // the file's changed hash refuses; and what was typed while it was out is
  // laid back on the sheet the server returned, still unsaved.
  async function oneSaveAtATime(sheet, paint, save) {
    if (sheet.saving) return;
    sheet.saving = true;
    paint();
    try {
      await save();
    } finally {
      sheet.saving = false;
      paint();
    }
  }

  const saveBusSheet = () => oneSaveAtATime(busSheet, paintBusControls, saveBusSheetNow);
  const saveOutputsSheet = () => oneSaveAtATime(outSheet, paintOutControls, saveOutputsSheetNow);
  const saveUserSheet = () => oneSaveAtATime(userSheet, paintUserControls, saveUserSheetNow);

  // What was typed while a Save was out, laid on the sheet the Save
  // returned: only the cells changed since it was sent, since the Save may
  // have rewritten others (a renamed bus, in every row that names it).
  function typedCells(row, sentValues, typedValues) {
    Object.keys(Object.assign({}, sentValues, typedValues)).forEach((c) => {
      if ((typedValues[c] || "") !== (sentValues[c] || "")) row[c] = typedValues[c];
    });
  }

  // The bus sheet's rows are matched by label; a bus added while the Save
  // was out is added again.
  function keepTypedBusRows(sent, typed) {
    typed.forEach((was) => {
      const row = busRow(was.label);
      if (row) typedCells(row.values, sent.get(was.label) || {}, was.values);
      else if (was.added) busSheet.rows.push(Object.assign({}, was, { values: Object.assign({}, was.values) }));
    });
    busSheet.dirty = busDirty();
  }

  // The outputs and user sheets: a row as typed is the row sent in its
  // place, found in the returned sheet by its key (the Save may reorder the
  // file); a row added while the Save was out is added again.
  function keepTypedRows(rows, key, sent, typed) {
    typed.forEach((was, i) => {
      if (i >= sent.length) { rows.push(Object.assign({}, was)); return; }
      const row = rows.find((r) => (r[key] || "") === (sent[i][key] || ""));
      if (row) typedCells(row, sent[i], was);
    });
  }

  async function saveBusSheetNow() {
    if (!(busSheet.dirty || busSheet.behind) || busSheet.refusals.length) return;
    if (!(await SP.checkServer())) {
      busSheet.note = "Nothing was saved: this page is out of date -- see the banner.";
      busSheet.noteKind = "error";
      redrawTables();
      return;
    }
    let data;
    let ok = false;
    const sent = busSaveRows();
    const sentValues = new Map(busSheet.rows.map((r) => [r.label, Object.assign({}, r.values)]));
    try {
      const r = await fetch("/api/build/bus-sheet/save", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_sha256: (busSheet.source && busSheet.source.sha256) || "",
          expected_bundle: SP.bundle() ? SP.bundle().directory : null,
          rows: sent,
          // The records this page read, as the input list's Save.
          record_count: ((busSheet.source && busSheet.source.records) || []).length,
        }),
      });
      data = await r.json();
      ok = r.ok;
    } catch (e) {
      data = { error: String(e) };
    }
    if (!ok) {
      if (data.stale === "bundle") SP.markStale(data.error);
      busSheet.refusals = (data.refusals || []).filter((r) => r.sheet === "busses.csv");
      busSheet.note = data.error || "couldn't save";
      busSheet.noteKind = "error";
      redrawTables();
      return;
    }
    const typed = JSON.stringify(busSaveRows()) !== JSON.stringify(sent) ? busSheet.rows : null;
    loadBusSheetPayload(data);
    if (typed) keepTypedBusRows(sentValues, typed);
    busSheet.note = savedNote(data, busSheet.dirty && typed);
    busSheet.noteKind = "ok";
    if (SP.refreshBuild) SP.refreshBuild();
    // plan.json changed: step 04 draws it again, and Apply re-reads its
    // pre-flight (the same as after a build).
    if (SP.planBuilt) SP.planBuilt();
    else await fetchPlan();
  }

  function discardBusSheet() {
    busSheet.rows = busSheet.rows.filter((r) => !r.added);
    busSheet.rows.forEach((r) => { r.values = Object.assign({}, r.original); });
    busSheet.dirty = false;
    busSheet.refusals = [];
    busSheet.note = "";
    redrawTables();
  }

  // ---- outputs.csv's editor ------------------------------------------------

  async function loadOutputsSheet() {
    if (!SP.bundle()) {
      loadOutputsSheetPayload({ outputs_sheet: null, derived: [] });
      outSheet.loaded = false;
      return;
    }
    try {
      const r = await fetch("/api/build/outputs-sheet");
      if (r.ok) loadOutputsSheetPayload(await r.json());
    } catch (e) {
      /* the table waits for it */
    }
  }

  function outDirty() {
    if (outSheet.rows.length !== outSheet.original.length) return true;
    return outSheet.rows.some((r, i) => outSheet.columns.some((c) => outRowEdited(i, c)));
  }

  function paintOutControls() {
    const unsaved = outSheet.dirty || outSheet.behind || !(outSheet.source && outSheet.source.present);
    document.querySelectorAll(".out-dirty-badge").forEach((n) => { n.hidden = !outSheet.dirty; });
    document.querySelectorAll("[data-out-discard]").forEach((n) => { n.hidden = !outSheet.dirty; });
    document.querySelectorAll("[data-out-save]").forEach((n) => {
      n.hidden = !unsaved;
      n.disabled = outSheet.refusals.length > 0 || !!outSheet.saving || SP.isStale();
    });
  }

  let outCheckTimer = null;
  function scheduleOutCheck() {
    clearTimeout(outCheckTimer);
    outCheckTimer = setTimeout(async () => {
      try {
        const r = await fetch("/api/build/outputs-sheet/check", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rows: outSheet.rows }),
        });
        if (!r.ok) return;
        outSheet.refusals = (await r.json()).refusals || [];
      } catch (e) {
        return;
      }
      redrawTables();
    }, 400);
  }

  function editOutCell(input) {
    const i = Number(input.dataset.outRow);
    const row = outSheet.rows[i];
    if (!row) return;
    row[input.dataset.outCol] = input.value;
    outSheet.dirty = outDirty();
    outSheet.note = "";
    input.classList.toggle("is-edited", outRowEdited(i, input.dataset.outCol));
    paintOutControls();
    scheduleOutCheck();
  }

  function toggleOutRun(key) {
    // A piece of a run an edit cut is open while the run it
    // came from is: closing it closes both.
    const run = outRuns().find((r) => ((outSheet.original[r[0]] || {}).output || "") === key);
    const parent = run && run.parent;
    if (outSheet.open[key] || (parent && outSheet.open[parent])) {
      outSheet.open[key] = false;
      if (parent) outSheet.open[parent] = false;
    } else {
      outSheet.open[key] = true;
    }
    redrawTables();
  }

  // Remove row: a socket added since the sheet was read is dropped; any other
  // says OFF, which Save carries out (see REMOVED).
  function removeOutRow(i) {
    if (!outSheet.rows[i]) return;
    if (!outSheet.original[i] || !outSheet.original[i].output) {
      outSheet.rows.splice(i, 1);
      outSheet.original.splice(i, 1);
    } else {
      outSheet.rows[i].source = REMOVED;
    }
    outSheet.dirty = outDirty();
    outSheet.note = "";
    redrawTables();
    scheduleOutCheck();
  }

  // Remove row on a folded run: every socket in it says OFF. The run opens,
  // as a run with an edit in it does, showing each row removed.
  function removeOutRun(key) {
    const run = outRuns().find((r) => ((outSheet.original[r[0]] || {}).output || "") === key);
    if (!run) return;
    run.forEach((i) => { outSheet.rows[i].source = REMOVED; });
    outSheet.dirty = outDirty();
    outSheet.note = "";
    redrawTables();
    scheduleOutCheck();
  }

  // A new row at the end, ready for its socket.
  function addOutSocket() {
    outSheet.rows.push({ output: "", source: "", notes: "" });
    outSheet.original.push({});
    outSheet.dirty = true;
    redrawTables();
    const box = document.querySelector(
      `#plan-render [data-out-row="${outSheet.rows.length - 1}"][data-out-col="output"], ` +
      `#desk-sheets-render [data-out-row="${outSheet.rows.length - 1}"][data-out-col="output"]`);
    if (box) box.focus();
  }

  async function saveOutputsSheetNow() {
    if (outSheet.refusals.length) return;
    if (!(await SP.checkServer())) {
      outSheet.note = "Nothing was saved: this page is out of date -- see the banner.";
      outSheet.noteKind = "error";
      redrawTables();
      return;
    }
    let data;
    let ok = false;
    const sent = JSON.stringify(outSheet.rows);
    try {
      const r = await fetch("/api/build/outputs-sheet/save", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_sha256: (outSheet.source && outSheet.source.sha256) || "",
          expected_bundle: SP.bundle() ? SP.bundle().directory : null,
          rows: JSON.parse(sent),
        }),
      });
      data = await r.json();
      ok = r.ok;
    } catch (e) {
      data = { error: String(e) };
    }
    if (!ok) {
      if (data.stale === "bundle") SP.markStale(data.error);
      outSheet.refusals = data.refusals || [];
      outSheet.note = data.error || "couldn't save";
      outSheet.noteKind = "error";
      redrawTables();
      return;
    }
    const typed = JSON.stringify(outSheet.rows) !== sent ? outSheet.rows : null;
    loadOutputsSheetPayload(data);
    if (typed) {
      keepTypedRows(outSheet.rows, "output", JSON.parse(sent), typed);
      outSheet.dirty = outDirty();
    }
    outSheet.note = savedNote(data, outSheet.dirty && typed);
    outSheet.noteKind = "ok";
    // busses.csv's Outputs cells may have followed: read it again.
    if (!busSheet.dirty) await loadBusSheet();
    if (SP.refreshBuild) SP.refreshBuild();
    if (SP.planBuilt) SP.planBuilt();
    else await fetchPlan();
  }

  function discardOutputsSheet() {
    outSheet.rows = outSheet.original.filter((r) => Object.keys(r).length)
      .map((r) => Object.assign({}, r));
    outSheet.original = outSheet.rows.map((r) => Object.assign({}, r));
    outSheet.dirty = false;
    outSheet.refusals = [];
    outSheet.note = "";
    redrawTables();
  }

  // ---- user.csv's editor ---------------------------------------------------

  async function loadUserSheet() {
    if (!SP.bundle()) {
      loadUserSheetPayload({ user_sheet: null, derived: [] });
      userSheet.loaded = false;
      return;
    }
    try {
      const r = await fetch("/api/build/user-sheet");
      if (r.ok) loadUserSheetPayload(await r.json());
    } catch (e) {
      /* the table waits for it */
    }
  }

  function userDirty() {
    if (userSheet.rows.length !== userSheet.original.length) return true;
    return userSheet.rows.some((r, i) => userSheet.columns.some((c) => userRowEdited(i, c)));
  }

  function paintUserControls() {
    document.querySelectorAll(".user-dirty-badge").forEach((n) => { n.hidden = !userSheet.dirty; });
    document.querySelectorAll("[data-user-discard]").forEach((n) => { n.hidden = !userSheet.dirty; });
    document.querySelectorAll("[data-user-save]").forEach((n) => {
      n.hidden = !(userSheet.dirty || userSheet.behind);
      n.disabled = userSheet.refusals.length > 0 || !!userSheet.saving || SP.isStale();
    });
  }

  let userCheckTimer = null;
  function scheduleUserCheck() {
    clearTimeout(userCheckTimer);
    userCheckTimer = setTimeout(async () => {
      try {
        const r = await fetch("/api/build/user-sheet/check", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rows: userSheet.rows }),
        });
        if (!r.ok) return;
        userSheet.refusals = (await r.json()).refusals || [];
      } catch (e) {
        return;
      }
      redrawTables();
    }, 400);
  }

  function editUserCell(input) {
    const row = userSheet.rows[Number(input.dataset.userRow)];
    if (!row) return;
    row[input.dataset.userCol] = input.value;
    // A slot moved between kinds takes that kind's cells: a user patch has
    // no tap or leg, a user signal starts at POST, both sides.
    if (input.dataset.userCol === "slot") {
      const kind = userKind(userSlotNumber(input.value));
      if (kind === "user patch" && (row.tap || row.leg)) {
        row.tap = ""; row.leg = "";
        setTimeout(redrawTables, 0);
      } else if (kind === "user signal" && !row.tap && !row.leg) {
        row.tap = "POST"; row.leg = "L+R";
        setTimeout(redrawTables, 0);
      }
    }
    userSheet.dirty = userDirty();
    userSheet.note = "";
    input.classList.toggle("is-edited", userRowEdited(Number(input.dataset.userRow), input.dataset.userCol));
    paintUserControls();
    scheduleUserCheck();
  }

  // Remove row: a slot added since the sheet was read is dropped; any other
  // says OFF, which Save carries out (see REMOVED).
  function removeUserRow(i) {
    const row = userSheet.rows[i];
    if (!row) return;
    if (!userSheet.original[i] || !userSheet.original[i].slot) {
      userSheet.rows.splice(i, 1);
      userSheet.original.splice(i, 1);
    } else {
      row.source = REMOVED;
      row.tap = "";
      row.leg = "";
    }
    userSheet.dirty = userDirty();
    userSheet.note = "";
    redrawTables();
    scheduleUserCheck();
  }

  // A new row on the next user signal no row has (USR 1-24), ready for its
  // source; the slot can be changed to any other.
  function addUserSlot() {
    const used = new Set(userSheet.rows.map((r) => userSlotNumber(r.slot)));
    let n = 1;
    while (used.has(n) && n < 24) n += 1;
    if (used.has(n)) n = 25;
    while (used.has(n) && n < 56) n += 1;
    userSheet.rows.push({ slot: `USR ${n}`, source: "", tap: n <= 24 ? "POST" : "",
      leg: n <= 24 ? "L+R" : "", name: "" });
    userSheet.original.push({});
    userSheet.dirty = true;
    redrawTables();
    const box = el("plan-render") && el("plan-render").querySelector(
      `[data-user-row="${userSheet.rows.length - 1}"][data-user-col="source"]`);
    if (box) box.focus();
  }

  async function saveUserSheetNow() {
    if (!(userSheet.dirty || userSheet.behind) || userSheet.refusals.length) return;
    if (!(await SP.checkServer())) {
      userSheet.note = "Nothing was saved: this page is out of date -- see the banner.";
      userSheet.noteKind = "error";
      redrawTables();
      return;
    }
    let data;
    let ok = false;
    const sent = JSON.stringify(userSheet.rows);
    try {
      const r = await fetch("/api/build/user-sheet/save", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_sha256: (userSheet.source && userSheet.source.sha256) || "",
          expected_bundle: SP.bundle() ? SP.bundle().directory : null,
          rows: JSON.parse(sent),
        }),
      });
      data = await r.json();
      ok = r.ok;
    } catch (e) {
      data = { error: String(e) };
    }
    if (!ok) {
      if (data.stale === "bundle") SP.markStale(data.error);
      userSheet.refusals = data.refusals || [];
      userSheet.note = data.error || "couldn't save";
      userSheet.noteKind = "error";
      redrawTables();
      return;
    }
    const typed = JSON.stringify(userSheet.rows) !== sent ? userSheet.rows : null;
    loadUserSheetPayload(data);
    if (typed) {
      keepTypedRows(userSheet.rows, "slot", JSON.parse(sent), typed);
      userSheet.dirty = userDirty();
    }
    userSheet.note = savedNote(data, userSheet.dirty && typed);
    userSheet.noteKind = "ok";
    if (SP.refreshBuild) SP.refreshBuild();
    if (SP.planBuilt) SP.planBuilt();
    else await fetchPlan();
  }

  function discardUserSheet() {
    userSheet.rows = userSheet.original.filter((r) => Object.keys(r).length)
      .map((r) => Object.assign({}, r));
    userSheet.original = userSheet.rows.map((r) => Object.assign({}, r));
    userSheet.dirty = false;
    userSheet.refusals = [];
    userSheet.note = "";
    redrawTables();
  }

  // ---- Desk sheets: busses.csv and outputs.csv before there is a plan -----
  //
  // A new show has no plan, and step 04's tables are drawn from one, so
  // neither sheet could be started. Here each is a card with New file
  // (`POST /api/build/<sheet>/new`: the columns and no rows, never over a
  // file that is there); once it exists the card is the same editable table
  // the built plan has, with the same Add row, Save and Discard. A Save
  // with no plan writes the sheet only, and says so; a build lays it on.
  function deskSheetsOpen() {
    const b = SP.bundle();
    return !!(b && !b.demo && !(current && current.plan));
  }

  async function newDeskSheet(sheet) {
    const buttons = document.querySelectorAll("[data-new-sheet]");
    buttons.forEach((b) => { b.disabled = true; });
    let data;
    let ok = false;
    try {
      const r = await fetch(`/api/build/${sheet}/new`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_bundle: SP.bundle() ? SP.bundle().directory : null }),
      });
      data = await r.json();
      ok = r.ok;
    } catch (e) {
      data = { error: String(e) };
    }
    const sheetState = sheet === "bus-sheet" ? busSheet : outSheet;
    if (!ok) {
      if (data.stale === "bundle") SP.markStale(data.error);
      sheetState.note = data.error || "couldn't create the file";
      sheetState.noteKind = "error";
      renderDeskSheets();
      return;
    }
    if (sheet === "bus-sheet") loadBusSheetPayload(data); else loadOutputsSheetPayload(data);
    sheetState.note = data.message || "";
    sheetState.noteKind = "ok";
    if (SP.refreshBuild) SP.refreshBuild();
    renderDeskSheets();
    const first = document.querySelector(sheet === "bus-sheet" ? "[data-bus-add]" : "[data-out-add]");
    if (first) first.focus();
  }

  function renderDeskSheets() {
    const host = el("desk-sheets");
    const out = el("desk-sheets-render");
    if (!host || !out) return;
    const open = deskSheetsOpen();
    host.hidden = !open;
    if (!open) { out.replaceChildren(); return; }
    busSheet.editable = true;
    outSheet.editable = true;
    const busPresent = !!(busSheet.source && busSheet.source.present);
    const outPresent = !!(outSheet.source && outSheet.source.present);
    const notStarted = (title, file, blurb, key, sheetState) => h("div", { class: "desk-sheet-card",
      id: `desk-sheet-${key}` },
      h("div", { class: "desk-sheet-head" }, h("h3", null, title),
        h("span", { class: "state" }, "Not started")),
      h("p", { class: "sheet-note" }, h("code", null, file), ": " + blurb),
      sheetState.note ? h("div", { class: `save-note is-${sheetState.noteKind || "ok"}`, role: "status" },
        sheetState.note) : null,
      h("button", { type: "button", class: "btn btn-secondary btn-sm", "data-new-sheet": key }, "New file"));
    const spacer = () => h("span", { class: "block-head-spacer" });
    const parts = [];
    parts.push(busPresent
      ? h("div", { class: "desk-sheet-card", id: "desk-sheet-bus-sheet" },
          blockHead("Busses", `${busSheet.rows.length} row${busSheet.rows.length === 1 ? "" : "s"} · busses.csv`,
            [spacer(), busControls()]),
          h("section", { class: "plan-table-section", id: "desk-busses-block" },
            busNoteBox(), busTable({}, {}), addButton(true, "data-bus-add", "Add a bus")))
      : notStarted("Busses", "busses.csv", "one row per bus, Main or Matrix: what it is for, what feeds it, " +
          "where it goes.", "bus-sheet", busSheet));
    parts.push(outPresent
      ? h("div", { class: "desk-sheet-card", id: "desk-sheet-outputs-sheet" },
          blockHead("Outputs", `${outSheet.rows.length} row${outSheet.rows.length === 1 ? "" : "s"} · outputs.csv`,
            [spacer(), outControls()]),
          h("section", { class: "plan-table-section", id: "desk-sockets-block" },
            outNoteBox(), outputsTable(), addButton(true, "data-out-add", "Add a socket")))
      : notStarted("Outputs", "outputs.csv", "one row per output socket the desk patches: the socket, " +
          "and its source in the desk's own words.", "outputs-sheet", outSheet));
    out.replaceChildren(frag(parts));
    paintFindingBadges();
  }

  function redrawTables() {
    const planned = !!(current && current.plan);
    if (!planned && !deskSheetsOpen()) return;
    // A redraw while a cell is being typed in (a check came back) puts the
    // cursor back where it was.
    const active = document.activeElement;
    const keep = active && active.dataset && (active.dataset.busCol || active.dataset.inputCol ||
      active.dataset.userCol || active.dataset.outCol)
      ? { bus: active.dataset.busRow, busCol: active.dataset.busCol, key: active.dataset.inputKey,
          col: active.dataset.inputCol, user: active.dataset.userRow, userCol: active.dataset.userCol,
          out: active.dataset.outRow, outCol: active.dataset.outCol,
          start: active.selectionStart, end: active.selectionEnd }
      : null;
    // The page stays where it was: replacing the tables under the reader
    // (a check came back, a Role was chosen) moved it about 40-100 px when the
    // browser re-anchored the scroll.
    const scrollX = window.scrollX;
    const scrollY = window.scrollY;
    try {
      if (planned) {
        renderPlan(el("plan-render"), current.plan, current.channel_display,
          current.bus_display, current.output_display);
        renderInputToolbar();
      } else {
        renderDeskSheets();
      }
    } catch (e) {
      console.error("Build step 04: failed to redraw the plan", e);
    }
    if (keep) {
      const selector = keep.outCol
        ? `[data-out-row="${CSS.escape(keep.out)}"][data-out-col="${CSS.escape(keep.outCol)}"]`
        : keep.userCol
        ? `[data-user-row="${CSS.escape(keep.user)}"][data-user-col="${CSS.escape(keep.userCol)}"]`
        : keep.busCol
          ? `[data-bus-row="${CSS.escape(keep.bus)}"][data-bus-col="${CSS.escape(keep.busCol)}"]`
          : `[data-input-key="${CSS.escape(keep.key || "")}"][data-input-col="${CSS.escape(keep.col)}"]`;
      const again = el(planned ? "plan-render" : "desk-sheets-render").querySelector(selector);
      if (again) {
        again.focus({ preventScroll: true });
        try { if (keep.start != null) again.setSelectionRange(keep.start, keep.end); } catch (e) { /* a select */ }
      }
    }
    if (window.scrollX !== scrollX || window.scrollY !== scrollY) window.scrollTo(scrollX, scrollY);
  }

  function renderCurrentPlan() {
    const view = el("plan-view");
    const empty = el("plan-empty");
    const output = el("sec-output");
    if (!current || !current.plan) {
      view.hidden = true;
      empty.hidden = false;
      if (output) output.hidden = true;
      const changes = el("sec-changes");
      if (changes) changes.hidden = true;
      if (!holdPlanFindings) publishPlanFindings([]);
      renderDeskSheets();
      renderPlanTile();
      return;
    }
    el("desk-sheets").hidden = true;
    try {
      renderPlan(el("plan-render"), current.plan, current.channel_display,
        current.bus_display, current.output_display);
      renderInputToolbar();
    } catch (e) {
      // A render failure must not be silent: an empty step looks exactly
      // like "no plan", which is what made the tag-ordering bug so
      // hard to notice.
      console.error("Build step 04: failed to render the plan", e);
      showRunMessage("Could not display this plan -- see the browser console.");
    }
    if (current.path) planPathInput.value = current.path;
    view.hidden = false;
    empty.hidden = true;
    if (output) output.hidden = false;
    seedConsoleModel();
    renderOptionsAside();
    if (!holdPlanFindings) publishPlanFindings(current.findings || []);
    renderPlanTile();
  }

  // ---- findings, and where each one came from ----------------------------
  // `jumps` is UI-only (see shell.js's dock): a Diagnostic has no idea
  // where on a screen its cause is shown, so the step that draws the
  // cause is the step that says.

  // The plan object a finding is about. Verify's `where` is structured
  // (`channels[Kick].patch`, `busses[Drums].processing`, `outputs[Main 1]`);
  // the critic's is the name as a person would write it ("Drums Comp",
  // "Main 1 / Matrix 1"), so that falls back to the longest plan name the
  // text contains -- longest first, or "Drums" would claim "Drums Comp".
  function planObjectFor(where) {
    const plan = current && current.plan;
    if (!plan || !where) return null;
    const channels = plan.channels || [];
    const kinds = { channels: "channel", busses: "bus", outputs: "output" };
    const m = /^(channels|busses|outputs)\[([^\]]+)\]/.exec(where);
    if (m) {
      let name = m[2];
      if (m[1] === "channels" && /^\d+$/.test(name)) {
        // `channels[10]` is channel NUMBER 10 where a preset finding says
        // it (`preset_expand`: "ch 10 ('Sample Pad')"); a structure
        // finding on a strip with no usable name gives its list index.
        // The number is tried first -- a list index read as a number
        // put every preset finding's jump one row down.
        const byNumber = channels.filter((c) => c && String(c.channel) === name)[0];
        const byIndex = channels[Number(name)];
        const found = byNumber || byIndex;
        if (found) name = found.name;
      }
      return { kind: kinds[m[1]], name: name };
    }
    const named = []
      .concat(channels.map((c) => ({ kind: "channel", name: c.name })))
      .concat(Object.keys(plan.busses || {}).map((n) => ({ kind: "bus", name: n })))
      .concat(Object.keys(plan.outputs || {}).map((n) => ({ kind: "output", name: n })))
      .filter((o) => o.name)
      .sort((a, b) => String(b.name).length - String(a.name).length);
    const text = String(where).toLowerCase();
    return named.filter((o) => text === String(o.name).toLowerCase())[0]
      || named.filter((o) => text.indexOf(String(o.name).toLowerCase()) !== -1)[0]
      || null;
  }

  // A finding about the conventions TEXT (FR-6.2) jumps to the step whose
  // file it quotes, and selects the quoted line in that step's editor.
  // Steps 01 and 03 are one editor each over the whole file (there is no
  // sections view), so there is no section card to land
  // on: `where` says which file ("instructions § Busses" is step 03's,
  // anything else step 01's) and `line` is the quote conventions_audit.py
  // checked is really there. A finding with no verified quote gets no
  // jump -- it still shows in the dock, with its quote in its message.
  function conventionsJump(finding) {
    const code = finding.code || "";
    if (!(/^conventions\./.test(code) || code === "critic.conventions")) return null;
    if (!finding.line) return null;
    const instructions = /^instructions/.test(finding.where || "");
    return {
      label: instructions ? "03 Instructions" : "01 Conventions",
      mode: "build",
      target: instructions ? "#instr-text" : "#conv-text",
      find: finding.line,
    };
  }

  function withJumps(finding) {
    // FR-X.15c: a grouped item (one message, many rows -- `members` from
    // webui.py's finding_groups) jumps to each member's row, so the
    // Findings column still counts it on every row it is about.
    if (Array.isArray(finding.members) && finding.members.length) {
      const seen = {};
      const jumps = [];
      finding.members.forEach((m) => {
        withJumps(m).jumps.forEach((j) => {
          const key = j.target + "\u0000" + (j.find || "");
          if (seen[key]) return;
          seen[key] = true;
          // Six links all reading "01 Conventions" say nothing; each
          // member's own quoted line tells them apart.
          const label = j.find
            ? j.label + ": " + (j.find.length > 28 ? j.find.slice(0, 27) + "…" : j.find)
            : j.label;
          jumps.push(Object.assign({}, j, { label: label }));
        });
      });
      return Object.assign({}, finding, { jumps: jumps, _producer: "plan" });
    }
    const object = planObjectFor(finding.where);
    const jumps = [];
    const text = conventionsJump(finding);
    if (text) jumps.push(text);
    // A change nobody asked for jumps to the list that says
    // what changed, as well as to its row.
    if (finding.code === "rebuild.unasked-change") {
      jumps.push({ label: "Changed since the last build", mode: "build", target: "#sec-changes" });
    }
    if (object && document.getElementById(cardId(object.kind, object.name))) {
      jumps.push({ label: object.name, mode: "build", target: "#" + cardId(object.kind, object.name) });
    }
    return Object.assign({}, finding, { jumps: jumps, _producer: "plan" });
  }

  // Replaces this step's own findings and leaves everybody else's alone
  // -- the dock is shared by three modes and four steps.
  function replaceFindings(producer, list) {
    SP.setFindings(SP.findings().filter((f) => f._producer !== producer));
    if (list.length) SP.addFindings(list);
  }

  function publishPlanFindings(list) {
    replaceFindings("plan", list.map(withJumps));
  }

  function publishRunFindings(list) {
    replaceFindings("run", (list || []).map((finding) => {
      // Build has no watch step, so the one finding
      // that says a build drafted watch conditions opens Watch, on the
      // rules editor whose Source column marks them Drafted.
      // Switching mode is what makes watch.js re-read watch.json, so the
      // rows the build just added are the rows the jump lands on.
      const jumps = finding.code === "build.watchlist-drafted"
        ? [{ label: "Review on Watch", mode: "watch", target: "#wc-panel" }]
        : [{ label: "04 Plan", mode: "build", target: "#run-panel" }];
      return Object.assign({}, finding, { jumps: jumps, _producer: "run" });
    }));
  }

  // A rebuild has to clear the list of findings in the side bar. The first
  // fix cleared only the producers that describe the plan ("plan", "run",
  // "apply-preflight", "build-refusal") and kept the rest, which read to
  // the engineer as a dock that was not cleared. So a build now empties the dock:
  // the last apply's ("apply") was about a plan this build replaces, and a
  // copy's provenance ("bundle-copy") was said once, when the copy was
  // made. Steps 01-03's findings ("build") are about the three source
  // files and are still true, so they come back when the build ends
  // (`SP.publishBuildFindings`), beside the run's and the new plan's.
  // The bundle bar's message goes too: it was about the last thing done.
  // The producers that describe the plan (and a refused Build): what step
  // 04's one-line findings summary counts.
  const PLAN_PRODUCERS = ["plan", "run", "apply-preflight", "build-refusal"];

  function clearFindingsForBuild() {
    holdPlanFindings = true;
    SP.clearFindings();
    if (SP.showBundleMessage) SP.showBundleMessage("");
  }

  const REFUSAL_STEP = { "build.no-conventions": "conventions",
                         "build.conventions-missing": "conventions",
                         "build.input-list-missing": "input_list" };

  function publishRefusal(list) {
    replaceFindings("build-refusal", list.map((finding) => {
      const step = REFUSAL_STEP[finding.code];
      const jumps = step
        ? [{ label: step === "conventions" ? "01 Conventions" : "02 Input list", mode: "build",
             target: "#tab-" + step.replace(/_/g, "-") }]
        : [];
      return Object.assign({}, finding, { jumps: jumps, _producer: "build-refusal", _step: step });
    }));
  }

  // A refusal is about a file that was not there. Once it is (Change
  // file, New file, a copy made in another program), its ERROR goes.
  function dropAnsweredRefusals(sources) {
    const kept = SP.findings().filter((f) => f._producer !== "build-refusal"
      || !(f._step && sources && sources[f._step] && sources[f._step].present));
    if (kept.length !== SP.findings().length) SP.setFindings(kept);
  }

  // Which plan.json is on screen, well enough to tell a rebuilt one: every
  // build stamps `meta` afresh (generated_at, the fingerprints).
  function planStamp(plan) {
    return plan && plan.plan ? String(plan.path) + "|" + JSON.stringify(plan.plan.meta || null) : "";
  }

  // ---- the run ----------------------------------------------------------

  function renderRun() {
    const badge = el("run-state");
    const labels = {
      running: ["Running", "state-stale"],
      done: ["Done", "state-loaded"],
      failed: ["Failed", "state-missing"],
      stopped: ["Stopped", "state-notset"],
    };
    runPanel.hidden = run.state === "idle" || !run.state;
    if (run.state === "running") openOptions();
    // A build under way says so on the Options heading, and
    // "No plan yet" stays down while it writes one.
    const building = el("options-building");
    if (building) building.hidden = run.state !== "running";
    const empty = el("plan-empty");
    if (empty && run.state === "running") empty.hidden = true;
    // A Build Changes that refused is not a failure: it said why, and wrote
    // nothing, which is what it is for.
    const refusedChanges = (run.command || [])[1] === "build-changes" && run.state === "failed"
      && changesState.preview && changesState.preview.refused;
    const label = refusedChanges ? ["Refused", "state-missing"]
      : (labels[run.state] || ["Idle", "state-notset"]);
    badge.textContent = label[0];
    badge.className = "state-badge " + label[1];
    let elapsed = run.elapsed_s;
    if (run.state === "running" && run.started_at) elapsed = Date.now() / 1000 - run.started_at;
    el("run-elapsed").textContent = elapsed != null ? Math.round(elapsed) + " s" : "";
    el("run-exit").textContent = run.exit_code != null ? "exit " + run.exit_code : "";
    el("run-last-command").textContent = (run.command || []).join(" ");
    const runLabel = document.querySelector("#run-panel .run-label");
    if (runLabel) runLabel.textContent = (run.command || [])[1] === "build-changes" ? "Build Changes" : "Build";
    // Stop: offered while the build runs; "Stopping…" once asked, until
    // the run lands in `stopped`.
    const running = run.state === "running";
    stopBtn.hidden = !running;
    stopBtn.disabled = !running || !!run.stop_requested || stopping || SP.isStale();
    stopBtn.textContent = (run.stop_requested || stopping) && running ? "Stopping…" : "Stop";
    if (!running) stopping = false;
    const stoppedBox = el("run-stopped");
    const stoppedText = run.state === "stopped" && run.stopped ? run.stopped.message : "";
    stoppedBox.textContent = stoppedText;
    stoppedBox.hidden = !stoppedText;
    const log = el("run-log");
    const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 4;
    log.textContent = (run.log || []).join("\n")
      || (run.state === "running" ? "Started -- waiting for the build's first line…" : "");
    if (atBottom) log.scrollTop = log.scrollHeight;
    // Folded closed by default (#run-log-fold); the summary says how much
    // is behind it, so a closed fold still shows the log is moving.
    const lines = (run.log || []).length;
    el("run-log-summary").textContent = "Build log output"
      + (lines ? " (" + (lines === 1 ? "1 line" : fmtCount(lines) + " lines") + ")" : "");
    renderProgress();
    renderPlanTile();
    renderCompile();
  }

  // ---- the live readout: which model call, how long, how much ----------
  // `run.progress` is GET /api/build/status's structured progress (the
  // provider's own ModelCallProgress, via a listener on the build's
  // thread) -- not scraped from the log. Read-only. The clock is worked
  // out here from `started_at`, so it keeps moving between polls and
  // while the model is silent, which is most of a hosted build: with
  // thinking not streamed, the elapsed time IS the progress.

  const PHASE_WORDS = {
    // The resolve step (2026-09-30): the house conventions and the domain
    // knowledge restated as one set of rules, made only when either changed.
    resolve: "Resolving the conventions",
    generator: "Generating the plan",
    // The one fix-up round (2026-09-29): verify's errors, or the format
    // check's, sent back to the generator's model for a corrected reply.
    fixup: "Fix-up round",
    critic: "Critic review",
    watchlist: "Drafting watch conditions",
  };
  const STAGE_WORDS = {
    waiting: "waiting for the first reply",
    thinking: "thinking",
    writing: "writing the answer",
    done: "done",
    failed: "failed",
    stopped: "stopped by you",
  };
  const LIVE_STAGES = ["waiting", "thinking", "writing"];

  function phaseName(label) {
    return PHASE_WORDS[label] || (label ? label : "Model call");
  }

  function fmtSeconds(s) {
    if (s == null || isNaN(s)) return "";
    s = Math.max(0, Math.round(s));
    if (s < 60) return s + " s";
    const m = Math.floor(s / 60);
    const rest = s % 60;
    return m + " m " + (rest < 10 ? "0" : "") + rest + " s";
  }

  function fmtCount(n) {
    return n == null ? "" : Number(n).toLocaleString("en-US");
  }

  function callElapsed(p) {
    if (run.state === "running" && LIVE_STAGES.indexOf(p.stage) >= 0 && p.started_at) {
      return Date.now() / 1000 - p.started_at;
    }
    return p.elapsed_s;
  }

  // "thinking ~1,200 · output ~3,400 tokens" while it runs (estimated from
  // characters, hence the ~); the provider's own numbers once it ends.
  function tokenWords(p) {
    if (p.total_output_tokens != null) {
      let words = "";
      if (p.input_tokens != null) words += fmtCount(p.input_tokens) + " in, ";
      words += fmtCount(p.total_output_tokens) + " out";
      if (p.thinking_tokens) words += " (~" + fmtCount(p.thinking_tokens) + " thinking)";
      return words;
    }
    const thinking = p.thinking_tokens == null ? "not streamed" : "~" + fmtCount(p.thinking_tokens);
    return "thinking " + thinking + " · output ~" + fmtCount(p.output_tokens || 0) + " tokens";
  }

  function renderProgress() {
    const box = el("run-progress");
    const bar = el("run-progress-bar");
    const status = el("status-build-progress");
    const running = run.state === "running";
    const p = run.progress || null;
    if (!running && !p) {
      box.hidden = true;
      if (status) status.hidden = true;
      return;
    }
    box.hidden = false;
    bar.classList.toggle("is-stopped", !running);
    const note = el("run-progress-note");
    let noteText = "";
    let summary = "";
    if (!p) {
      // Running, no model call yet: the build is reading the show.
      el("run-progress-phase").textContent = "Starting";
      el("run-progress-stage").textContent = "reading the show's files";
      el("run-progress-elapsed").textContent = fmtSeconds(
        run.started_at ? Date.now() / 1000 - run.started_at : run.elapsed_s);
      el("run-progress-tokens").textContent = "";
      el("run-progress-tokens").hidden = true;
      summary = "starting";
    } else {
      const live = running && LIVE_STAGES.indexOf(p.stage) >= 0;
      let stage = STAGE_WORDS[p.stage] || p.stage || "";
      if (p.stage === "waiting" && p.streams === false) stage = "waiting for the reply";
      if (running && !live) stage += " -- the build carries on";
      // "Critic (claude-sonnet-5, effort medium)": the critic and the
      // watchlist run at their own effort, so the effort is named with
      // the model (it is "" from a provider that has none).
      const who = [p.model, p.effort ? "effort " + p.effort : ""].filter(Boolean).join(", ");
      el("run-progress-phase").textContent = phaseName(p.phase) + (who ? " (" + who + ")" : "");
      el("run-progress-stage").textContent = stage;
      el("run-progress-elapsed").textContent = fmtSeconds(callElapsed(p));
      el("run-progress-tokens").textContent = tokenWords(p);
      el("run-progress-tokens").hidden = false;
      if (live && p.stage === "thinking" && p.thinking_tokens == null) {
        noteText = "This model does not stream its thinking, so its tokens are counted "
          + "when the call ends -- until then the clock is the progress.";
      } else if (live && p.streams === false) {
        noteText = "This provider does not stream: the reply arrives all at once.";
      }
      summary = (p.phase || "model") + " · " + (STAGE_WORDS[p.stage] || p.stage) + " · "
        + fmtSeconds(callElapsed(p));
    }
    note.textContent = noteText;
    note.hidden = !noteText;

    // One chip per model call: the finished ones with their time and
    // spend, the one in flight marked. A phase-based indicator that only
    // claims what has happened -- the build does not announce its next call.
    const list = el("run-progress-calls");
    list.textContent = "";
    const calls = (p && p.calls) || [];
    calls.forEach((call) => {
      const li = document.createElement("li");
      const failed = call.stage === "failed";
      const halted = call.stage === "stopped";
      li.className = failed ? "is-failed" : (halted ? "is-stopped" : "");
      // Each chip names its call's model: the critic and the watchlist
      // run on their own (Haiku by default, 2026-09-28), so "Critic ·
      // claude-haiku-4-5 · 12s" next to "Generator · claude-sonnet-5 ·
      // effort high · 3m" is the split the INFO line announced.
      li.textContent = (failed ? "✗ " : (halted ? "■ " : "✓ ")) + phaseName(call.label) + " · "
        + (call.model ? call.model + " · " : "")
        + (call.effort ? "effort " + call.effort + " · " : "")
        + fmtSeconds(call.elapsed_s)
        + (call.total_output_tokens != null ? " · " + fmtCount(call.total_output_tokens) + " out" : "");
      list.appendChild(li);
    });
    if (p && running && LIVE_STAGES.indexOf(p.stage) >= 0) {
      const li = document.createElement("li");
      li.className = "is-active";
      li.textContent = "● " + phaseName(p.phase) + " · "
        + (p.model ? p.model + " · " : "")
        + (p.effort ? "effort " + p.effort + " · " : "") + fmtSeconds(callElapsed(p));
      list.appendChild(li);
    }
    list.hidden = !list.children.length;
    renderLive(p, running);

    if (status) {
      status.hidden = !running;
      status.textContent = running ? summary : "";
    }
  }

  // ---- what the model is writing -----------------------------------------
  // `progress.outline` is the server's tolerant read of the JSON the model
  // has written so far: the part it is on, the names in each part, and
  // the item in progress. Drawn as sentences, not as JSON scrolling by --
  // "Channels · now: Ch 10 T.Sax -- DCA: Horns" is what tells a person
  // whether to press Stop. By default only the latest message
  // shows, in a box two lines tall; the parts and names written so far,
  // and the raw tail, are each one click away, folded closed.

  const SECTION_WORDS = {
    channels: "Channels", busses: "Busses", dcas: "DCAs",
    mute_groups: "Mute groups", outputs: "Mains and Matrix",
    category_colors: "Colors",
    findings: "Findings", conditions: "Watch conditions",
  };
  const FIELD_WORDS = {
    dca: "DCA", mute_group: "mute groups", bus_sends: "sends", main_routes: "mains",
    patch: "patch", alt_patch: "alternate patch", processing: "processing", source: "source", fader: "fader",
    provenance: "provenance", destination: "destination", destinations: "destinations",
    sends: "sends", pair: "pair",
  };
  const NAMES_SHOWN = 14;

  function sectionName(key) {
    if (SECTION_WORDS[key]) return SECTION_WORDS[key];
    const words = String(key || "").replace(/_/g, " ");
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  function itemWords(item) {
    if (!item) return "";
    let who = item.name || "(unnamed)";
    if (item.section === "channels" && item.number != null) who = "Ch " + item.number + " " + who;
    const parts = [];
    const values = item.values || {};
    Object.keys(values).forEach((field) => {
      if (values[field].length) {
        parts.push((FIELD_WORDS[field] || field.replace(/_/g, " ")) + ": " + values[field].join(", "));
      }
    });
    let text = who;
    if (parts.length) text += " — " + parts.join(" · ");
    if (item.field && !values[item.field]) {
      text += (parts.length ? " · " : " — ") + "writing " + (FIELD_WORDS[item.field] || item.field.replace(/_/g, " "));
    }
    return text;
  }

  function renderLive(p, running) {
    const box = el("run-live");
    const outline = p && p.outline;
    const tail = (p && p.tail) || "";
    const thinkingLine = (p && p.thinking_line) || "";
    const show = !!(p && (outline || tail || thinkingLine));
    box.hidden = !show;
    if (!show) return;

    const thinking = el("run-live-thinking");
    // The summary line belongs to the thinking stretch; once the model is
    // writing, what it writes is the better account.
    const showThinking = !!thinkingLine && (p.stage === "thinking" || !outline);
    thinking.textContent = showThinking ? "Thinking: " + thinkingLine : "";
    thinking.hidden = !showThinking;

    const now = el("run-live-now");
    now.textContent = "";
    if (outline && outline.section) {
      // Finished: what it wrote last. In flight: what it is writing now.
      // Stopped or failed part way: what it was writing when it ended.
      const inFlight = running && LIVE_STAGES.indexOf(p.stage) >= 0;
      const verb = outline.complete ? "Wrote " : (inFlight ? "Writing " : "Was writing ");
      const strong = document.createElement("strong");
      strong.textContent = verb + sectionName(outline.section);
      now.appendChild(strong);
      if (outline.item && outline.item.section === outline.section) {
        const item = outline.complete ? Object.assign({}, outline.item, { field: null }) : outline.item;
        now.appendChild(document.createTextNode(
          (outline.complete ? " — last: " : (inFlight ? " — now: " : " — at: ")) + itemWords(item)));
      }
    }
    // One message at a time in the two-line box: the thinking line while
    // the model thinks, what it is writing once it writes.
    now.hidden = !now.textContent || showThinking;

    const list = el("run-live-sections");
    list.textContent = "";
    ((outline && outline.sections) || []).forEach((part) => {
      const li = document.createElement("li");
      if (outline.section === part.name) li.className = "is-current";
      const label = document.createElement("span");
      label.className = "run-live-section";
      label.textContent = sectionName(part.name) + " (" + part.count + ")";
      li.appendChild(label);
      const names = part.names || [];
      const shown = names.slice(-NAMES_SHOWN);
      const earlier = part.count - shown.length;
      let text = shown.length ? ": " + (earlier > 0 ? "… " : "") + shown.join(", ") : "";
      li.appendChild(document.createTextNode(text));
      list.appendChild(li);
    });
    list.hidden = !list.children.length;
    const written = el("run-live-written");
    written.hidden = list.hidden;
    const total = ((outline && outline.sections) || []).reduce((n, part) => n + (part.count || 0), 0);
    el("run-live-written-summary").textContent = "Model output ("
      + (list.children.length === 1 ? "1 part" : list.children.length + " parts")
      + ", " + (total === 1 ? "1 item" : fmtCount(total) + " items")
      + (outline && outline.complete ? ")" : " so far)");

    const pre = el("run-live-tail");
    const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 4;
    pre.textContent = tail || "(nothing written yet)";
    if (atBottom) pre.scrollTop = pre.scrollHeight;
  }

  async function fetchPlan() {
    try {
      const r = await fetch("/api/plan");
      current = r.ok ? await r.json() : null;
    } catch (e) {
      current = null;
    }
    // The bus sheet comes with it (an edit not saved yet is kept).
    if (!busSheet.dirty) await loadBusSheet();
    if (!userSheet.dirty) await loadUserSheet();
    if (!outSheet.dirty) await loadOutputsSheet();
    renderCurrentPlan();
    loadBuildChanges();
  }

  async function poll() {
    let status;
    try {
      const r = await fetch("/api/build/status");
      status = await r.json();
    } catch (e) {
      pollTimer = setTimeout(poll, 2000);
      return;
    }
    const wasRunning = run.state === "running";
    run = status;
    renderRun();
    if (run.state === "running") {
      pollTimer = setTimeout(poll, 1000);
      return;
    }
    pollTimer = null;
    if (wasRunning && (run.command || [])[1] === "build-changes") {
      // Build Changes wrote nothing: its preview is the page's to show.
      await loadBuildChanges();
      renderRun();
      return;
    }
    publishRunFindings(run.findings);
    if (wasRunning) {
      const before = planStamp(current);
      await fetchPlan();
      // A failed build, or one stopped before it wrote, leaves plan.json
      // as it was: the dock then shows only what this run said.
      holdPlanFindings = false;
      if (planStamp(current) !== before) {
        publishPlanFindings((current && current.findings) || []);
        if (SP.planBuilt) SP.planBuilt();
      }
      // The source files' own findings, emptied with the rest when the
      // build started (see `clearFindingsForBuild`).
      if (SP.publishBuildFindings) SP.publishBuildFindings();
      // A new plan.json records new fingerprints: re-read the sources so
      // the Stale badge answers for the plan that just landed.
      if (SP.refreshBuild) SP.refreshBuild();
    }
  }

  // The elapsed counter ticks between polls: a number that only moves
  // once a second when the server answers is one that stops when the
  // server does, which is the case it most needs to show.
  setInterval(() => { if (run.state === "running") renderRun(); }, 250);

  async function startBuild() {
    showRunMessage("");
    openOptions();
    if (!modelSelect.value) {
      showRunMessage("Choose the console model first -- a build refuses to guess it.");
      modelSelect.focus();
      return;
    }
    runBtn.disabled = true;
    // A build writes plan.json into the bundle the SERVER has open. If that
    // is no longer the one this page shows (restarted, or another tab
    // opened one), the stale-page banner goes up and nothing is sent.
    if (!(await SP.checkServer())) {
      showRunMessage("Nothing was sent: this page is out of date -- reload it.");
      renderPlanTile();
      return;
    }
    try {
      const r = await fetch("/api/build/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // `expected_bundle` (FR-6.11): the bundle this page shows. A build
        // writes into the bundle the SERVER has open; a mismatch is a 409.
        body: JSON.stringify({ console_model: modelSelect.value, critic: critic.checked,
                               expected_bundle: SP.bundle() ? SP.bundle().directory : null }),
      });
      const data = await r.json();
      if (!r.ok) {
        if (data.stale === "bundle") SP.markStale(data.error);
        showRunMessage(data.error || "couldn't start the build");
        // A file that is not there is a to-do on its tile
        // until now -- pressing Build is when it becomes an ERROR, in the
        // dock, jumping back to the tile that needs it.
        publishRefusal(data.findings || []);
        renderPlanTile();
        return;
      }
      run = data;
      clearFindingsForBuild();
      // The build moves plan.json aside as it starts: the plan on screen
      // is the one being replaced, not current.
      current = null;
      renderCurrentPlan();
      renderRun();
      if (!pollTimer) pollTimer = setTimeout(poll, 500);
    } catch (e) {
      showRunMessage(String(e));
      renderPlanTile();
    }
  }

  // Opening the folded build log lands on its latest line.
  const logFold = el("run-log-fold");
  if (logFold) {
    logFold.addEventListener("toggle", () => {
      const log = el("run-log");
      if (logFold.open && log) log.scrollTop = log.scrollHeight;
    });
  }

  bindTableEvents(el("plan-render"));
  bindTableEvents(el("desk-sheets-render"));
  // The dock changed (a rebuild, a pre-flight, a tick): recount the rows.
  if (SP.onFindingsChange) {
    SP.onFindingsChange(paintFindingBadges);
    SP.onFindingsChange(paintFindingsSummary);
  }
  // Step 02's rows changed. An edit made HERE only re-marks the rows (the
  // table is not redrawn under the cursor); anything else -- an edit in
  // step 02, a row added or removed, Save, Discard -- redraws, so the two
  // views never disagree.
  if (SP.inputEditor) {
    SP.inputEditor.onChange((origin) => {
      if (origin === "plan") markRowProblems();
      else redrawTables();
      scheduleInputCheck();
    });
  }
  const editLink = el("plan-input-edit-link");
  if (editLink) editLink.addEventListener("click", () => SP.activateStep("input_list"));

  // Stop: `POST /api/build/stop`. The server closes the model call's
  // connection at once; this page keeps polling until the run reads
  // `stopped`, whose sentence says what (if anything) was written.

  async function stopBuild() {
    if (run.state !== "running") return;
    stopping = true;
    renderRun();
    try {
      const r = await fetch("/api/build/stop", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_bundle: SP.bundle() ? SP.bundle().directory : null }),
      });
      const data = await r.json();
      if (!r.ok) {
        stopping = false;
        if (data.stale === "bundle") SP.markStale(data.error);
        showRunMessage(data.error || "couldn't stop the build");
        renderRun();
        // A 409 is usually a build that ended by itself a moment ago: the
        // next poll draws how it ended.
        if (!pollTimer) pollTimer = setTimeout(poll, 250);
        return;
      }
      run = data;
      renderRun();
      if (!pollTimer) pollTimer = setTimeout(poll, 250);
    } catch (e) {
      stopping = false;
      showRunMessage(String(e));
      renderRun();
    }
  }

  runBtn.addEventListener("click", buildAsking);
  stopBtn.addEventListener("click", stopBuild);
  el("plan-rebuild-btn").addEventListener("click", rebuild);
  el("status-rebuild-btn").addEventListener("click", rebuild);
  // A Save, a file changed in another program, a build that landed: each
  // re-reads the sources, and the Stale badge follows.
  SP.onBuildChange((sources) => {
    renderPlanTile();
    dropAnsweredRefusals(sources);
  });
  // The stale-page banner went up: Build plan and both Rebuilds go off
  // with every other control that writes.
  SP.onStale(() => renderPlanTile());
  // A Save in step 02 or 04 laid the input list onto plan.json: draw it.
  if (SP.onPlanBuilt) SP.onPlanBuilt(() => fetchPlan());

  // ---- open a plan.json that is somewhere else ---------------------------
  // What `/setup` did, kept for a plan that is not this bundle's: the
  // in-browser equivalent of `atoo ui --plan`. Read-only.

  async function loadPlanPath() {
    const path = (planPathInput.value || "").trim();
    if (!path) {
      showRunMessage("Enter a plan.json path.");
      return;
    }
    showRunMessage("");
    try {
      const r = await fetch("/api/plan/load", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: path }),
      });
      const data = await r.json();
      if (!r.ok || data.error) {
        showRunMessage(data.error || "Could not load that plan.");
        return;
      }
      current = data;
      renderCurrentPlan();
    } catch (e) {
      showRunMessage("Could not reach the Atoo server.");
    }
  }

  el("plan-load-btn").addEventListener("click", loadPlanPath);
  // Version H's loop: a finding sends you back to the instructions, you
  // correct them, you build again. The tab's own click opens the step.
  el("back-to-instructions").addEventListener("click", () => el("tab-instructions").click());
  planPathInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") { ev.preventDefault(); loadPlanPath(); }
  });

  // A different show is a different plan: the server swaps in the new
  // bundle's plan.json (or none) on the same event, so re-read it.
  SP.onBundleChange(() => {
    modelSelect.value = "";
    modelNote.hidden = true;
    // The last build was the last show's: its log and its
    // findings go with it -- the server forgets it on the same event. A
    // build still running carries on and reports when it ends.
    if (run.state !== "running") {
      run = { state: "idle" };
      renderRun();
      publishRunFindings([]);
    }
    // A refused Build was about the last show's files.
    publishRefusal([]);
    commandPreview();
    fetchPlan();
  });

  // ---- first paint -------------------------------------------------------
  // shell.js ran first and has drawn steps 01-03, so the editors a
  // finding's jump link looks for already exist.
  renderCurrentPlan();
  // Watch's Edit sheets, or a "Sheet differs from desk" row's
  // Show in Build 04, brings this page to step 04 (the watch keeps running
  // on the server), says so, and finds the row it was sent to. The line
  // goes when the page leaves Build.
  const fromWatchLine = el("plan-from-watch");
  SP.sheetsFromWatch = (row) => {
    SP.activateMode("build");
    SP.activateStep("plan");
    if (fromWatchLine) fromWatchLine.hidden = false;
    if (row && /^plan-(channel|bus|output)-[a-z0-9-]*$/.test(row) && SP.jumpTo) {
      SP.jumpTo({ mode: "build", target: "#" + row });
    }
  };
  if (el("plan-back-to-watch")) {
    el("plan-back-to-watch").addEventListener("click", () => SP.activateMode("watch"));
  }
  SP.onModeChange((mode) => {
    if (mode !== "build" && fromWatchLine) fromWatchLine.hidden = true;
  });
  // Keeping a change in the show (Apply's "Keep this in the show") wrote
  // plan.json and the sheets: step 04 reads them again, as after a Save.
  SP.sheetsChanged = async () => {
    await Promise.all([loadBusSheet(), loadUserSheet(), loadOutputsSheet()]);
    if (SP.refreshBuild) SP.refreshBuild();
    if (SP.planBuilt) SP.planBuilt();
    else await fetchPlan();
  };
  Promise.all([loadBusSheet(), loadUserSheet(), loadOutputsSheet()]).then(() => {
    // With no plan too: the Desk sheets cards were drawn before the sheets
    // arrived, and a show that already has busses.csv or outputs.csv shows
    // them as tables, not as "Not started". redrawTables draws nothing when
    // there is neither a plan nor a show that can have these cards.
    redrawTables();
    loadBuildChanges();
  });
  commandPreview();
  renderRun();
  if (run.state === "running") {
    // The page was opened (or reloaded) while a build runs.
    clearFindingsForBuild();
    poll();
  } else publishRunFindings(run.findings);
})();
