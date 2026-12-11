// Debounced writes and reconciliation of study changes from another tab.
(function (root) {
  const same = (left, right) => JSON.stringify(left) === JSON.stringify(right);
  const recordKeys = {
    bookmarks: (row) => row.uid || `${row.paper_key}::${row.q_no}`,
    notes: (row) => row.uid || row.paper_key,
    attempts: (row) => JSON.stringify([row.uid, row.submitted_at || "", row.chosen || ""]),
    mastery: (row) => row.uid,
    compositions: (row) => JSON.stringify([row.paper_key, row.uid]),
    highlights: (row) => JSON.stringify([row.paper_key, row.id]),
  };

  function overlappingCounters(base, local, external) {
    return Object.entries(external || {}).some(([key, replicas]) => Object.entries(replicas || {}).some(([device, theirs]) => {
      const original = base?.[key]?.[device], ours = local?.[key]?.[device];
      return ours && !same(original, ours) && !same(original, theirs);
    }));
  }

  function reconcile(state, before, outside, normalizePaper = (paper) => paper) {
    const sync = root.VerbaSync;
    const snapshot = state.snapshot;
    const records = state.webRecords;
    const changedStudy = !same(before.snapshot, outside.snapshot) || !same(before.webRecords, outside.webRecords);
    const papers = (value) => Array.isArray(value) ? value : [];
    const basePapers = papers(before.customPapers), outsidePapers = papers(outside.customPapers);
    const changedPapers = !same(basePapers, outsidePapers);
    if (!changedStudy && !changedPapers) return { changed: false, conflict: false };

    const originalStudy = before.snapshot?.vocab_study;
    const ourStudy = snapshot.vocab_study;
    const externalStudy = outside.snapshot?.vocab_study;
    let conflict = overlappingCounters(originalStudy?.daily_stats, ourStudy?.daily_stats, externalStudy?.daily_stats);
    function retainRows(baseRows, localRows, otherRows, mergedRows, key) {
      const base = new Map(baseRows.map((row) => [key(row), row]));
      const local = new Map(localRows.map((row) => [key(row), row]));
      const other = new Map(otherRows.map((row) => [key(row), row]));
      return mergedRows.filter((row) => {
        const id = key(row);
        const original = base.get(id), ours = local.get(id), theirs = other.get(id);
        const oursChanged = !same(original, ours), theirsChanged = !same(original, theirs);
        if (oursChanged && theirsChanged && !same(ours, theirs)) conflict = true;
        // Honor an explicit deletion when the other tab kept its original row.
        return !original || (ours && theirs) || (oursChanged && theirsChanged);
      });
    }

    let changed = false;
    if (changedStudy) {
      const base = sync.normalizeSnapshot(before.snapshot);
      const theirs = sync.normalizeSnapshot(outside.snapshot);
      const previous = sync.normalizeWebRecords(before.webRecords);
      const external = sync.normalizeWebRecords(outside.webRecords);
      const merged = sync.mergeState(snapshot, records, { snapshot: theirs, web_records: external }, false);
      const localCards = sync.normalizeSnapshot(snapshot).vocabulary;
      merged.snapshot.vocabulary = retainRows(base.vocabulary, localCards, theirs.vocabulary,
        merged.snapshot.vocabulary, (row) => root.VerbaVocabCore.wordKey(row.term));
      const local = sync.normalizeWebRecords(records);
      for (const [field, key] of Object.entries(recordKeys)) {
        merged.web_records[field] = retainRows(previous[field], local[field], external[field], merged.web_records[field], key);
      }
      changed = !same(snapshot, merged.snapshot) || !same(records, merged.web_records);
      if (changed) {
        state.snapshot = merged.snapshot;
        state.webRecords = merged.web_records;
      }
    }
    if (changedPapers) {
      const original = new Map(basePapers.filter((paper) => paper?.paper_key).map((paper) => [paper.paper_key, paper]));
      const local = new Map(state.customPapers.map((paper) => [paper.paper_key, paper]));
      const next = new Map();
      for (const raw of outsidePapers) {
        try {
          const paper = normalizePaper(raw);
          if (paper?.paper_key) next.set(paper.paper_key, paper);
        } catch { /* Ignore invalid papers as on startup. */ }
      }
      for (const key of new Set([...original.keys(), ...local.keys()])) {
        const ours = local.get(key), theirs = next.get(key), previous = original.get(key);
        if (same(ours, previous)) continue;
        if (!same(theirs, previous) && !same(ours, theirs)) conflict = true;
        if (ours) next.set(key, ours);
        else if (same(theirs, previous)) next.delete(key);
      }
      const papers = Array.from(next.values());
      if (!same(state.customPapers, papers)) {
        changed = true;
        state.customPapers = papers;
      }
    }
    return { changed, conflict };
  }

  function createWriter(write, delay = 250) {
    let timer = null;
    let pending = false;
    function flush(force = false) {
      clearTimeout(timer);
      timer = null;
      if (!pending && !force) return;
      pending = true;
      write();
      pending = false;
    }
    return {
      schedule() {
        pending = true;
        if (timer === null) timer = setTimeout(() => {
          try { flush(); } catch { /* The app displays the failure and offers a retry. */ }
        }, delay);
      },
      flush,
      get pending() { return pending; },
    };
  }

  root.VerbaStateStorage = { createWriter, reconcile };
})(window);
