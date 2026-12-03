function evaluate(rows, config) {
  const feature = "equal_weight_cross_sectional_ranks";

  function ranks(values) {
    const sorted = values.map((value, index) => ({value, index}));
    sorted.sort((a, b) => a.value - b.value);
    const ranked = Array(values.length);
    let first = 0;
    while (first < sorted.length) {
      let end = first + 1;
      while (end < sorted.length && sorted[end].value === sorted[first].value) {
        end += 1;
      }
      const averageRank = (first + end + 1) / 2;
      for (let i = first; i < end; i += 1) {
        ranked[sorted[i].index] = averageRank;
      }
      first = end;
    }
    return ranked;
  }

  function correlation(pairs) {
    const firstRanks = ranks(pairs.map(pair => pair[0]));
    const secondRanks = ranks(pairs.map(pair => pair[1]));
    const combined = firstRanks.map((firstRank, index) => (firstRank + secondRanks[index]) / 2);
    const featureRanks = ranks(combined);
    const responseRanks = ranks(pairs.map(pair => pair[2]));
    const center = (pairs.length + 1) / 2;
    let product = 0;
    let featureSquares = 0;
    let responseSquares = 0;
    for (let i = 0; i < pairs.length; i += 1) {
      const x = featureRanks[i] - center;
      const y = responseRanks[i] - center;
      product += x * y;
      featureSquares += x * x;
      responseSquares += y * y;
    }
    const scale = Math.sqrt(featureSquares * responseSquares);
    return scale === 0 ? null : product / scale;
  }

  function dateString(value) {
    return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
  }

  function mean(values) {
    if (values.length === 0) return null;
    return values.reduce((sum, value) => sum + value, 0) / values.length;
  }

  const byDate = new Map();
  const observedDates = new Set();
  let excludedTiming = 0;
  let excludedValue = 0;
  for (const row of rows) {
    if (dateString(row.date)) observedDates.add(row.date);
    if (!dateString(row.date) || !dateString(row.feature_available_on)
        || !dateString(row.label_end) || row.feature_available_on > row.date
        || row.label_end <= row.date) {
      excludedTiming += 1;
      continue;
    }
    if (!Number.isFinite(row.feature_a) || !Number.isFinite(row.feature_b)
        || !Number.isFinite(row.return_next)) {
      excludedValue += 1;
      continue;
    }
    if (!byDate.has(row.date)) byDate.set(row.date, []);
    byDate.get(row.date).push([row.feature_a, row.feature_b, row.return_next]);
  }

  const dates = Array.from(observedDates).sort();
  const daily = [];
  const constantDates = [];
  const smallDates = [];
  for (const date of dates) {
    const pairs = byDate.get(date) || [];
    if (pairs.length < 4) {
      smallDates.push(date);
      continue;
    }
    const ic = correlation(pairs);
    if (ic === null) {
      constantDates.push(date);
      continue;
    }
    daily.push({date, n: pairs.length, ic});
  }

  const values = daily.map(entry => entry.ic);
  const average = mean(values);
  const direction = average === null ? 0 : Math.sign(average);
  const midpoint = Math.floor(values.length / 2);
  return {
    feature,
    rows: rows.length,
    observedDates: dates.length,
    sampleStart: dates[0] || null,
    sampleEnd: dates[dates.length - 1] || null,
    excludedTiming,
    excludedValue,
    smallDates,
    constantDates,
    validDates: values.length,
    average,
    firstHalf: mean(values.slice(0, midpoint)),
    secondHalf: mean(values.slice(midpoint)),
    sameSignFraction: values.length === 0
      ? null
      : values.filter(value => direction !== 0 && Math.sign(value) === direction).length / values.length,
    daily
  };
}
