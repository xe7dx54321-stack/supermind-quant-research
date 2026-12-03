function evaluate(rows, config) {
  const minimumPairs = 4;
  const groups = new Map();
  const score = row => row.feature_b;

  for (const row of rows) {
    if (!groups.has(row.date)) groups.set(row.date, new Map());
    const group = groups.get(row.date);
    if (group.has(row.security_id)) throw new Error("Duplicate security on one date");
    group.set(row.security_id, row);
  }

  const dates = [...groups.keys()].sort();
  const byDate = dates.map(date => {
    const group = [...groups.get(date).values()];
    const pairs = group.filter(row => Number.isFinite(score(row)) && Number.isFinite(row.return_next));
    let ic = null;
    let status = "INSUFFICIENT_PAIRS";
    if (pairs.length >= minimumPairs) {
      ic = spearman(pairs.map(score), pairs.map(row => row.return_next));
      status = ic === null ? "CONSTANT_RANK" : "EVALUATED";
    }
    return { date, rows: group.length, pairs: pairs.length, ic, status };
  });

  const midpoint = Math.floor(byDate.length / 2);
  const first = summarize(byDate.slice(0, midpoint));
  const second = summarize(byDate.slice(midpoint));
  const overall = summarize(byDate);
  return {
    metrics: {
      mean_ic: overall.mean_ic,
      first_half_mean_ic: first.mean_ic,
      second_half_mean_ic: second.mean_ic,
      evaluated_dates: overall.evaluated_dates,
      first_half_evaluated_dates: first.evaluated_dates,
      second_half_evaluated_dates: second.evaluated_dates,
      paired_coverage: overall.paired_coverage,
      positive_ic_fraction: overall.positive_ic_fraction,
    },
    by_date: byDate,
  };
}

function ranks(values) {
  const order = values.map((value, index) => ({ value, index }));
  order.sort((left, right) => left.value - right.value);
  const result = Array(values.length);
  let start = 0;
  while (start < order.length) {
    let end = start + 1;
    while (end < order.length && order[end].value === order[start].value) end += 1;
    const averageRank = (start + 1 + end) / 2;
    for (let i = start; i < end; i += 1) result[order[i].index] = averageRank;
    start = end;
  }
  return result;
}

function spearman(first, second) {
  const x = ranks(first);
  const y = ranks(second);
  const midpoint = (x.length + 1) / 2;
  let covariance = 0;
  let varianceX = 0;
  let varianceY = 0;
  for (let i = 0; i < x.length; i += 1) {
    const dx = x[i] - midpoint;
    const dy = y[i] - midpoint;
    covariance += dx * dy;
    varianceX += dx * dx;
    varianceY += dy * dy;
  }
  return varianceX && varianceY ? covariance / Math.sqrt(varianceX * varianceY) : null;
}

function summarize(days) {
  const evaluated = days.filter(day => day.ic !== null);
  const rowCount = days.reduce((sum, day) => sum + day.rows, 0);
  const pairCount = days.reduce((sum, day) => sum + day.pairs, 0);
  return {
    evaluated_dates: evaluated.length,
    paired_coverage: rowCount ? pairCount / rowCount : null,
    mean_ic: evaluated.length ? evaluated.reduce((sum, day) => sum + day.ic, 0) / evaluated.length : null,
    positive_ic_fraction: evaluated.length ? evaluated.filter(day => day.ic > 0).length / evaluated.length : null,
  };
}
