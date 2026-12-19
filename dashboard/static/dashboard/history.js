(() => {
  const {rows, step} = JSON.parse(document.getElementById('history-data').textContent);
  const charts = [];
  const time = new Intl.DateTimeFormat(undefined, {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC'
  });
  const colors = ['#9be0ab', '#f5b979'];
  const measurements = [
    ['Temperature', '°C', [['CPU peak', 2], ['Battery peak', 3]]],
    ['Utilization', '%', [['CPU', 1], ['Memory', 6]]],
    ['Battery level', '%', [['Charge', 4]]],
    ['Net battery power', 'W', [['Positive while charging', 5]]],
    ['Wi-Fi', 'MB/s', [['Download', 7], ['Upload', 8]]],
    ['Disk', 'MB/s', [['Read', 9], ['Write', 10]]]
  ];
  const grid = document.getElementById('history-grid');
  const points = [];
  rows.forEach((row, i) => {
    if (i && row[0] - rows[i - 1][0] > step * 1.5) points.push([row[0] - step]);
    points.push(row);
  });
  for (const [title, unit, fields] of measurements) {
    const card = document.createElement('section');
    card.className = 'panel history-chart';
    const heading = document.createElement('h2');
    heading.textContent = title + ' · ' + unit;
    const plot = document.createElement('div');
    const canvas = document.createElement('canvas');
    canvas.setAttribute('aria-label', title);
    canvas.setAttribute('role', 'img');
    plot.append(canvas);
    card.append(heading, plot);
    grid.append(card);
    const datasets = fields.map(([label, column], i) => ({
      label, borderColor: colors[i], backgroundColor: colors[i], borderWidth: 2,
      pointRadius: rows.length < 3 ? 3 : 0, pointHoverRadius: 4,
      data: points.map(row => ({x: row[0], y: row[column] ?? null}))
    }));
    charts.push(new Chart(canvas, {
      type: 'line', data: {datasets},
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        interaction: {mode: 'index', intersect: false},
        onHover(event, items, active) {
          if (!items.length) return;
          const index = items[0].index;
          for (const chart of charts) {
            if (chart === active) continue;
            const selected = chart.data.datasets.map((_, datasetIndex) => ({datasetIndex, index}));
            chart.setActiveElements(selected);
            chart.tooltip.setActiveElements(selected, {x: chart.scales.x.getPixelForValue(points[index][0]), y: 0});
            chart.update('none');
          }
        },
        plugins: {
          legend: {labels: {color: '#c7dacf', boxWidth: 12}},
          tooltip: {callbacks: {
            title: items => items.length ? new Date(items[0].parsed.x * 1000).toISOString().slice(0, 19).replace('T', ' ') + ' UTC' : '',
            label: item => item.dataset.label + ' ' + item.parsed.y.toFixed(2) + ' ' + unit
          }}
        },
        scales: {
          x: {type: 'linear', ticks: {maxTicksLimit: 4, color: '#a7baac', callback: v => time.format(v * 1000)}, grid: {display: false}},
          y: {ticks: {color: '#a7baac'}, grid: {color: '#314039'}}
        }
      }
    }));
  }
})();
