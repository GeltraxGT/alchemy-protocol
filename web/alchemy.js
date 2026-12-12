"use strict";
/* Alchemy Protocol — in-browser simulation.
   Lead records (dirt: missing, malformed, duplicate, outlier, stale) are
   refined through five vessels into gold. Seeded and deterministic: the same
   run number with the same settings always produces the same batch.
   Zero external resources; everything below is computed live. */

var DIRT_TYPES = ["missing", "malformed", "duplicate", "outlier", "stale"];

/* Each vessel: base cost per record, the dirt it specialises in, how much of
   that dirt it removes, how much of every other dirt it incidentally removes,
   and the severity beyond which it rejects a record outright. */
var STAGES = [
  { id: "calcination",  name: "Calcination",  cost: 3, specialty: "stale",
    removes: 0.85, incidental: 0.10, cap: 0.91,
    reject: "stale beyond burning — the copy predates the source" },
  { id: "dissolution",  name: "Dissolution",  cost: 4, specialty: "malformed",
    removes: 0.80, incidental: 0.10, cap: 0.83,
    reject: "malformed beyond recovery — the value will not parse" },
  { id: "separation",   name: "Separation",   cost: 4, specialty: "duplicate",
    removes: 0.90, incidental: 0.05, cap: 0.83,
    reject: "duplicates inseparable — two records claim one identity" },
  { id: "distillation", name: "Distillation", cost: 5, specialty: "outlier",
    removes: 0.75, incidental: 0.10, cap: 0.73,
    reject: "outlier beyond distilling — outside every plausible range" },
  { id: "coagulation",  name: "Coagulation",  cost: 3, specialty: "missing",
    removes: 0.70, incidental: 0.15, cap: 0.67,
    reject: "too much missing to set — the gold would be mostly guesswork" }
];

var BATCH_SIZE = 24;
var BASE_SEED = 20261213;
var CATALYST_DISCOUNT = 0.2; /* a remembered signature costs a fifth */

/* ---------- deterministic RNG (mulberry32) ---------- */
function rng(seed) {
  var a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    var t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/* ---------- numbers in words ---------- */
var ONES = ["zero","one","two","three","four","five","six","seven","eight","nine",
  "ten","eleven","twelve","thirteen","fourteen","fifteen","sixteen","seventeen",
  "eighteen","nineteen"];
var TENS = ["","","twenty","thirty","forty","fifty","sixty","seventy","eighty","ninety"];
function wordsUnder1000(n) {
  var parts = [];
  if (n >= 100) { parts.push(ONES[Math.floor(n / 100)] + " hundred"); n %= 100; }
  if (n >= 20) {
    parts.push(TENS[Math.floor(n / 10)] + (n % 10 ? "-" + ONES[n % 10] : ""));
  } else if (n > 0 || parts.length === 0) {
    parts.push(ONES[n]);
  }
  return parts.join(" ");
}
function numberInWords(n) {
  n = Math.round(n);
  if (n < 0) return "minus " + numberInWords(-n);
  if (n < 1000) return wordsUnder1000(n);
  var thousands = Math.floor(n / 1000), rest = n % 1000;
  return wordsUnder1000(thousands) + " thousand" +
    (rest ? " " + wordsUnder1000(rest) : "");
}
function percentInWords(fraction) {
  return numberInWords(Math.round(fraction * 100)) + " percent";
}

/* ---------- the simulation ---------- */
function makeBatch(seed, dirtRate) {
  var rand = rng(seed);
  var records = [];
  for (var i = 0; i < BATCH_SIZE; i++) {
    var dirt = {};
    DIRT_TYPES.forEach(function (type) {
      /* dirtRate is the chance a dirt type is present; severity then skews
         with the rate so a dirtier slider means worse dirt, not just more. */
      dirt[type] = rand() < dirtRate
        ? Math.min(1, 0.25 + rand() * (0.35 + dirtRate * 0.65))
        : rand() * 0.08;
    });
    records.push({ id: i + 1, dirt: dirt, alive: true, failedAt: null, reason: null });
  }
  return records;
}
function impurity(record) {
  var sum = 0;
  DIRT_TYPES.forEach(function (type) { sum += record.dirt[type]; });
  return sum / DIRT_TYPES.length;
}
function signature(record) {
  /* The stone remembers coarse impurity signatures, not whole records. */
  return DIRT_TYPES.map(function (type) {
    return Math.round(record.dirt[type] * 4);
  }).join(".");
}

/* Runs one batch through the vessels. Pure with respect to (seed, dirtRate,
   catalystOn, stone): returns per-stage snapshots for display plus totals. */
function transmute(seed, dirtRate, catalystOn, stone) {
  var records = makeBatch(seed, dirtRate);
  var snapshots = [];
  var totalCost = 0, hits = 0, misses = 0;

  STAGES.forEach(function (stage) {
    var entering = records.filter(function (r) { return r.alive; });
    var stageCost = 0, stageHits = 0;

    entering.forEach(function (record) {
      var key = stage.id + "|" + signature(record);
      var remembered = catalystOn && stone.has(key);
      if (remembered) { hits++; stageHits++; }
      else if (catalystOn) { misses++; }
      var charge = stage.cost * (remembered ? CATALYST_DISCOUNT : 1);
      stageCost += charge;

      if (record.dirt[stage.specialty] > stage.cap) {
        record.alive = false;
        record.failedAt = stage.name;
        record.reason = stage.reject;
      } else {
        DIRT_TYPES.forEach(function (type) {
          var rate = type === stage.specialty ? stage.removes : stage.incidental;
          record.dirt[type] *= (1 - rate);
        });
      }
      if (catalystOn && !remembered) stone.add(key);
    });

    totalCost += stageCost;
    var leaving = records.filter(function (r) { return r.alive; });
    snapshots.push({
      stage: stage,
      entered: entering.length,
      left: leaving.length,
      rejectedHere: entering.length - leaving.length,
      cost: stageCost,
      hits: stageHits,
      avgImpurity: leaving.length
        ? leaving.reduce(function (s, r) { return s + impurity(r); }, 0) / leaving.length
        : 1,
      states: records.map(function (r) {
        return { id: r.id, alive: r.alive, impurity: impurity(r),
                 failedAt: r.failedAt, reason: r.reason };
      })
    });
  });

  var gold = records.filter(function (r) { return r.alive; });
  var slag = records.filter(function (r) { return !r.alive; });
  return {
    snapshots: snapshots,
    records: records,
    gold: gold, slag: slag,
    totalCost: totalCost, hits: hits, misses: misses,
    purity: gold.length
      ? 1 - gold.reduce(function (s, r) { return s + impurity(r); }, 0) / gold.length
      : 0
  };
}

/* ---------- display ---------- */
var $ = function (sel) { return document.querySelector(sel); };
var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

var state = {
  runIndex: 0,
  stone: new Set(),
  totalHits: 0,
  totalMisses: 0,
  running: false
};

function flaskSVG() {
  var clipId = "clip-" + Math.random().toString(36).slice(2, 8);
  var outline = "M30 4 h14 v26 c12 6 20 17 20 31 a27 27 0 1 1 -54 0 c0 -14 8 -25 20 -31 z";
  return '<svg viewBox="0 0 74 104" role="presentation">' +
    '<clipPath id="' + clipId + '"><path d="' + outline + '"/></clipPath>' +
    '<g clip-path="url(#' + clipId + ')">' +
    '<path class="liquid" d="M6 62 q16 -8 31 0 t31 0 v42 h-62 z" fill="#6b6f76"/>' +
    '<g class="bubbles"><circle cx="28" cy="78" r="3.2"/><circle cx="40" cy="84" r="2.4"/>' +
    '<circle cx="48" cy="74" r="2.8"/></g></g>' +
    '<path d="' + outline + '" fill="rgba(255,252,244,.35)" ' +
    'stroke="#9a6b1f" stroke-width="2.5"/>' +
    '<rect x="27" y="2" width="20" height="6" rx="2" fill="#9a6b1f"/></svg>';
}

/* lead grey -> pale straw -> gold, by remaining impurity */
function liquidColor(avgImpurity) {
  var t = Math.max(0, Math.min(1, 1 - avgImpurity * 2.2));
  var from = [107, 111, 118], to = [201, 146, 14];
  var rgb = from.map(function (c, i) { return Math.round(c + (to[i] - c) * t); });
  return "rgb(" + rgb.join(",") + ")";
}

function chipLabel(recordState, finished) {
  var num = (recordState.id < 10 ? "0" : "") + recordState.id;
  if (!recordState.alive) return "slag-" + num;
  return (finished ? "Au-" : "Pb-") + num;
}

function renderFlow(states, finished) {
  var flow = $("#flow");
  flow.querySelectorAll(".chip").forEach(function (c) { c.remove(); });
  var empty = $("#flow-empty");
  if (empty) empty.remove();
  states.forEach(function (s) {
    var chip = document.createElement("span");
    chip.className = "chip" + (!s.alive ? " slag" : finished ? " gold" : "");
    chip.textContent = chipLabel(s, finished);
    chip.title = !s.alive
      ? "rejected at " + s.failedAt + " — " + s.reason
      : "impurity " + percentInWords(s.impurity);
    flow.appendChild(chip);
  });
}

function renderStageStats(snapshot) {
  var vessel = document.querySelector('[data-stage="' + snapshot.stage.id + '"]');
  vessel.querySelector(".liquid").setAttribute("fill", liquidColor(snapshot.avgImpurity));
  vessel.querySelector(".stage-stats").textContent =
    "in " + snapshot.entered + " · out " + snapshot.left +
    (snapshot.rejectedHere ? " · slag " + snapshot.rejectedHere : "") +
    "\npurity " + percentInWords(1 - snapshot.avgImpurity) +
    " · cost " + numberInWords(snapshot.cost) +
    (snapshot.hits ? "\nstone recalled " + numberInWords(snapshot.hits) + " times" : "");
  vessel.querySelector(".stage-stats").style.whiteSpace = "pre-line";
}

function announce(text) { $("#announcer").textContent = text; }

function renderTotals(result, catalystOn) {
  $("#purity-words").textContent = result.gold.length
    ? percentInWords(result.purity)
    : "no gold to assay";
  $("#purity-note").textContent = result.gold.length
    ? "Assayed across the " + numberInWords(result.gold.length) +
      " records that survived all five vessels."
    : "Every record was rejected. Lower the dirt, or accept the slag.";
  $("#cost-words").textContent =
    numberInWords(result.totalCost) + " furnace-units";
  $("#cost-note").textContent = catalystOn
    ? "With the stone warm: " + numberInWords(result.hits) + " remembered signatures " +
      "charged at a fifth, " + numberInWords(result.misses) + " learned at full price."
    : "Stone cold: every signature charged at full price, nothing remembered.";
  $("#stone-words").textContent = catalystOn
    ? "remembers " + numberInWords(state.stone.size) + " signatures"
    : "cold and unremembering";
  $("#stone-note").textContent = catalystOn
    ? "Recalled " + numberInWords(state.totalHits) + " times so far. Stale memory is " +
      "the risk: a remembered outcome is reused even if the world changed."
    : "Switch it on and repeated impurity signatures cost a fifth — at the risk of " +
      "reusing a stale outcome.";
  $("#yield-words").textContent =
    numberInWords(result.gold.length) + " gold, " +
    numberInWords(result.slag.length) + " slag";
  $("#yield-note").textContent =
    "Of " + numberInWords(BATCH_SIZE) + " lead records in. Gold plus slag always " +
    "equals lead — nothing vanishes.";

  var list = $("#slag-list");
  list.innerHTML = "";
  if (!result.slag.length) {
    list.innerHTML = '<p class="none">Nothing rejected — the whole batch transmuted.</p>';
  } else {
    var ul = document.createElement("ul");
    result.slag.forEach(function (r) {
      var li = document.createElement("li");
      var num = (r.id < 10 ? "0" : "") + r.id;
      li.innerHTML = "<span class=\"mono\">Pb-" + num + "</span> rejected at <strong>" +
        r.failedAt + "</strong> — " + r.reason + ".";
      ul.appendChild(li);
    });
    list.appendChild(ul);
  }
}

function sleep(ms) {
  return new Promise(function (resolve) { setTimeout(resolve, ms); });
}

async function runBatch() {
  if (state.running) return;
  state.running = true;
  var runBtn = $("#run");
  runBtn.disabled = true;
  runBtn.textContent = "Transmuting…";

  var dirtRate = Number($("#dirt").value) / 100;
  var catalystOn = $("#catalyst").checked;
  var seed = BASE_SEED + state.runIndex * 7919;
  state.runIndex += 1;

  var result = transmute(seed, dirtRate, catalystOn, state.stone);
  state.totalHits += result.hits;
  state.totalMisses += result.misses;

  var vessels = document.querySelectorAll(".vessel");
  if (reducedMotion.matches) {
    result.snapshots.forEach(renderStageStats);
    renderFlow(result.snapshots[result.snapshots.length - 1].states, true);
  } else {
    for (var i = 0; i < result.snapshots.length; i++) {
      vessels.forEach(function (v, j) { v.classList.toggle("active", i === j); });
      renderStageStats(result.snapshots[i]);
      renderFlow(result.snapshots[i].states, i === result.snapshots.length - 1);
      await sleep(620);
    }
    vessels.forEach(function (v) { v.classList.remove("active"); });
  }

  renderTotals(result, catalystOn);
  announce("Batch complete: " + numberInWords(result.gold.length) + " gold, " +
    numberInWords(result.slag.length) + " slag, purity " +
    percentInWords(result.purity) + ", cost " +
    numberInWords(result.totalCost) + " furnace-units.");
  runBtn.disabled = false;
  runBtn.textContent = "Transmute a batch";
  state.running = false;
}

function clearBench() {
  if (state.running) return;
  state.runIndex = 0;
  state.stone.clear();
  state.totalHits = 0;
  state.totalMisses = 0;
  document.querySelectorAll(".vessel").forEach(function (v) {
    v.classList.remove("active");
    v.querySelector(".liquid").setAttribute("fill", "#6b6f76");
    v.querySelector(".stage-stats").textContent = "awaiting lead";
  });
  $("#flow").innerHTML = '<span class="flow-label">Batch</span>' +
    '<span id="flow-empty">no lead on the bench yet — transmute a batch to begin</span>';
  $("#purity-words").textContent = "not yet assayed";
  $("#cost-words").textContent = "nothing spent";
  $("#stone-words").textContent = $("#catalyst").checked
    ? "warm, but remembers nothing yet" : "cold and unremembering";
  $("#yield-words").textContent = "no batch yet";
  $("#slag-list").innerHTML = '<p class="none">Nothing rejected yet.</p>';
  announce("Bench cleared. The stone has forgotten everything.");
}

function syncDirtLabel() {
  $("#dirt-value").textContent =
    numberInWords(Number($("#dirt").value)) + " percent of fields arrive dirty";
}
function syncCatalystLabel() {
  $("#catalyst-state").textContent = $("#catalyst").checked
    ? "catalyst cache on — remembered signatures cost a fifth"
    : "catalyst cache off — every signature at full price";
}

function init() {
  document.querySelectorAll(".flask").forEach(function (f) { f.innerHTML = flaskSVG(); });
  $("#dirt").addEventListener("input", syncDirtLabel);
  $("#catalyst").addEventListener("change", syncCatalystLabel);
  $("#run").addEventListener("click", runBatch);
  $("#reset").addEventListener("click", clearBench);
  document.addEventListener("keydown", function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    var tag = (e.target && e.target.tagName) || "";
    if (tag === "TEXTAREA" || (tag === "INPUT" && e.target.type === "text")) return;
    if (e.key === "r" || e.key === "R") { e.preventDefault(); runBatch(); }
    if (e.key === "c" || e.key === "C") { e.preventDefault(); clearBench(); }
  });
  syncDirtLabel();
  syncCatalystLabel();

  var warmUp = reducedMotion.matches ? 60 : 650;
  setTimeout(function () {
    $("#loading").hidden = true;
    $("#app").setAttribute("aria-busy", "false");
    announce("The furnace is warm. Transmute a batch when ready.");
  }, warmUp);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
