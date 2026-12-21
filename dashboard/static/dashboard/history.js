(() => {
  const get = id => document.getElementById(id);
  const data = JSON.parse(get('history-data').textContent);
  const {rows, step, start, end, jobs, events} = data;
  const params = new URLSearchParams(location.search);
  const local = params.get('zone') === 'local';
  const live = params.get('live') === '1';
  const span = end - start;
  const charts = [];
  const colors = ['#9be0ab', '#f5b979', '#80bef8', '#e6a6df'];

  function stamp(seconds) {
    const date = new Date(seconds * 1000);
    if (local) date.setTime(date.getTime() - date.getTimezoneOffset() * 60000);
    return date.toISOString().slice(0, 19);
  }
  function navigate(changes) {
    const query = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value == null) query.delete(key);
      else query.set(key, value);
    }
    location.search = query.toString();
  }
  function range(a, b, job = null) {
    const until = Math.min(Math.round(b), Math.floor(Date.now() / 1000));
    const since = Math.max(Math.round(a), until - 366 * 86400);
    if (since < until) navigate({start: since, end: until, job, live: null, window: null});
  }
  get('from').value = stamp(start);
  get('to').value = stamp(end);
  get('zone').value = local ? 'local' : 'UTC';
  for (const key of ['zone', 'metric', 'container']) {
    get(key).onchange = event => navigate({[key]: event.target.value});
  }
  for (const link of document.querySelectorAll('a[href^="?window="]')) {
    link.onclick = event => {
      event.preventDefault();
      navigate({window: new URL(link.href).searchParams.get('window'), start: null, end: null, job: null});
    };
  }
  get('range').onsubmit = event => {
    event.preventDefault();
    const seconds = field => Date.parse(get(field).value + (local ? '' : 'Z')) / 1000;
    const a = seconds('from'), b = seconds('to');
    if (a >= b || b - a > 366 * 86400 || a * 1000 >= Date.now()) {
      get('to').setCustomValidity('Select a past interval of up to 366 days.');
      get('to').reportValidity();
      return;
    }
    range(a, b);
  };
  get('range').oninput = () => get('to').setCustomValidity('');
  get('earlier').onclick = () => range(start - span, start);
  get('later').onclick = () => {
    const until = Math.min(end + span, Math.floor(Date.now() / 1000));
    range(until - span, until);
  };
  get('closer').disabled = span <= 30;
  get('closer').onclick = () => range(start + span / 4, end - span / 4);
  get('wider').onclick = () => range(start - span / 2, end + span / 2);
  get('live').textContent = live ? 'Pause' : 'Live · 30s';
  get('live').onclick = () => live ? range(start, end) :
    navigate({live: 1, start: null, end: null, job: null, window: params.get('window') || '1'});
  if (live) setInterval(() => {
    if (!document.hidden && document.activeElement === document.body) location.reload();
  }, 30000);

  function table(parent, labels) {
    const heading = document.createElement('h2');
    heading.textContent = 'Jobs';
    const wrap = document.createElement('div');
    wrap.className = 'panel table-panel';
    const element = document.createElement('table');
    const header = element.createTHead().insertRow();
    for (const text of labels) {
      const th = document.createElement('th');
      th.textContent = text;
      header.append(th);
    }
    wrap.append(element);
    parent.append(heading, wrap);
    return element.createTBody();
  }
  function rowLink(body, label, callback, cells) {
    const row = body.insertRow();
    const button = document.createElement('button');
    button.className = 'history-link';
    button.textContent = label;
    button.onclick = callback;
    row.insertCell().append(button);
    for (const cell of cells) row.insertCell().textContent = cell ?? '—';
    return row;
  }
  if (jobs.length) {
    const body = table(get('jobs'), ['Job', 'Start', 'Duration', 'State', 'Copied', 'Skipped', 'MB', 'CPU s', 'Peak process MiB']);
    for (const [id, name, a, b, result, error, copied, skipped, bytes, cpu, peak] of jobs) {
      const until = b ?? (result === 'running' ? end : a);
      const row = rowLink(body, name, () => range(a - 900, until + 900, id),
        [stamp(a).replace('T',' '), b ? (b - a) + ' s' : null, error || result, copied, skipped,
         bytes == null ? null : (bytes / 1e6).toFixed(2), cpu?.toFixed(2), peak?.toFixed(1)]);
      if (params.get('job') === id) row.className = 'selected-job';
    }
  }
  const source = get('origin');
  for (const name of new Set(events.map(event => event[1]))) source.add(new Option(name, name));
  function showEvents() {
    const body = get('event-list');
    body.replaceChildren();
    for (const [at, name, message] of events) {
      if (source.value && source.value !== name) continue;
      if (!(name + ' ' + message).toLowerCase().includes(get('filter').value.toLowerCase())) continue;
      rowLink(body, stamp(at).replace('T',' '), () => range(at - 900, at + 900), [name, message]);
    }
    if (!body.rows.length) {
      const cell = body.insertRow().insertCell();
      cell.colSpan = 3;
      cell.textContent = 'No matching events.';
    }
  }
  get('filter').oninput = source.onchange = showEvents;
  showEvents();
  if (data.qnap && data.qnap[1] != null) {
    const [at, ok, missed] = data.qnap;
    const state = Date.now() / 1000 - at > 10 ? 'status stale' : ok ? 'writing' : 'unconfirmed';
    const indicator = get('history-replica');
    indicator.textContent = 'QNAP History · ' + state + ' at ' + stamp(at).replace('T', ' ') +
      (local ? ' local' : ' UTC') + ' · ' + missed + ' unsent samples since collector start';
    indicator.hidden = false;
  }
  const processes = data.processes || [];
  function selectSample(index) {
    const [at, leaders, lost, count] = processes[index];
    get('process-time').value = index;
    get('process-at').textContent = stamp(at).replace('T', ' ') + (local ? ' local' : ' UTC');
    get('process-coverage').textContent = count + ' processes sampled. ' +
      (lost == null ? 'Disk tracing unavailable.' : lost ? lost + ' disk events missed.' :
        'Disk activity is attributed to the submitting task, which may be a kernel worker.');
    get('process-prev').disabled = index === 0;
    get('process-next').disabled = index === processes.length - 1;
    const body = get('process-rows');
    body.replaceChildren();
    for (const process of leaders) {
      const row = body.insertRow();
      for (const value of process) row.insertCell().textContent = value ?? '—';
    }
  }
  if (processes.length) {
    const slider = get('process-time');
    slider.max = processes.length - 1;
    slider.oninput = () => selectSample(Number(slider.value));
    get('process-prev').onclick = () => selectSample(Math.max(0, Number(slider.value) - 1));
    get('process-next').onclick = () => selectSample(Math.min(processes.length - 1, Number(slider.value) + 1));
    get('process-last').onclick = () => selectSample(processes.length - 1);
    selectSample(processes.length - 1);
  }
  if (!rows.length) return;

  const bands = {
    id: 'jobs',
    beforeDatasetsDraw(chart) {
      const {ctx, chartArea: area, scales: {x}} = chart;
      const pixel = ts => Math.max(area.left, Math.min(area.right, x.getPixelForValue(ts)));
      ctx.save();
      for (const [id, , a, b, result] of jobs) {
        ctx.fillStyle = result === 'failed' ? '#ed716333' : '#7fbaff26';
        if (params.get('job') === id) ctx.fillStyle = '#7fbaff44';
        const until = b ?? (result === 'running' ? end : a);
        ctx.fillRect(pixel(a), area.top, Math.max(2, pixel(until) - pixel(a)), area.height);
      }
      for (const [at, origin] of events) {
        if (!['alarm','System','power','History'].includes(origin)) continue;
        ctx.fillStyle = origin === 'alarm' ? '#ff9e75aa' : '#d1e4d44d';
        ctx.fillRect(pixel(at), area.top, 1, area.height);
      }
      ctx.restore();
    }
  };
  const grid = get('history-grid');
  function chart(title, unit, fields, samples = rows, interval = step) {
    if (!samples.some(row => fields.some(([, column]) => row[column] != null))) return;
    const points = [];
    samples.forEach((row, i) => {
      if (i && row[0] - samples[i - 1][0] > interval * 1.5) points.push([row[0] - interval]);
      points.push(row);
    });
    const card = document.createElement('section');
    card.className = 'panel history-chart';
    const heading = document.createElement('h2');
    heading.textContent = title + (unit ? ' · ' + unit : '');
    const plot = document.createElement('div');
    const canvas = document.createElement('canvas');
    canvas.setAttribute('aria-label', title);
    canvas.setAttribute('role', 'img');
    plot.append(canvas);
    card.append(heading, plot);
    grid.append(card);
    const datasets = fields.map(([label, column], i) => ({
      stepped: ['Power source', 'Wi-Fi power saving'].includes(title) ? 'after' : false,
      label, borderColor: colors[i], backgroundColor: colors[i], borderWidth: 2,
      spanGaps: step === 1 && (title.startsWith('Wi-Fi ') || ['Sensor', 'Memory', 'Collector CPU',
        'Collector memory', 'Battery capacity', 'Charge cycles', 'Battery level'].includes(title)) ? 6 : false,
      pointRadius: points.length < 3 ? 3 : 0, pointHoverRadius: 4,
      data: points.map(row => ({x: Math.max(start, row[0]), y: row[column] ?? null}))
    }));
    charts.push(new Chart(canvas, {
      type: 'line', data: {datasets}, plugins: [bands],
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        onClick(event, items) {
          if (!processes.length || !items.length) return;
          const at = points[items[0].index][0];
          const index = processes.findLastIndex(row => row[0] === at);
          if (index >= 0) selectSample(index);
        },
        interaction: {mode: 'index', intersect: false},
        onHover(event, items, active) {
          if (!items.length) return;
          const at = points[items[0].index][0];
          for (const other of charts) {
            if (other === active) continue;
            const series = other.data.datasets[0].data;
            const index = series.findLastIndex(p => p.x <= at);
            const selected = index < 0 ? [] : other.data.datasets.flatMap((d, datasetIndex) =>
              d.data[index].y == null ? [] : [{datasetIndex, index}]);
            other.setActiveElements(selected);
            other.tooltip.setActiveElements(selected, {x: other.scales.x.getPixelForValue(at), y: 0});
            other.update('none');
          }
        },
        plugins: {
          legend: {labels: {color: '#c7dacf', boxWidth: 12}},
          tooltip: {callbacks: {
            title: items => items.length ? stamp(items[0].parsed.x).replace('T', ' ') : '',
            label: item => item.dataset.label + ' ' + item.parsed.y.toFixed(2) + ' ' + unit
          }}
        },
        scales: {
          x: {type: 'linear', min: start, max: end, ticks: {maxTicksLimit: 5, color: '#a7baac',
            callback: v => span >= 86400 ? stamp(v).slice(5, 10) : stamp(v).slice(11, step === 1 ? 19 : 16)}, grid: {display: false}},
          y: {ticks: {color: '#a7baac'}, grid: {color: '#314039'}}
        }
      }
    }));
  }
  for (const row of rows) {
    for (const state of ['battery', 'adapter', 'charging']) {
      row.push(row[24] ? Number(row[24] === state) : null);
    }
  }
  chart('Temperature', '°C', [['CPU peak', 2], ['Battery peak', 3]]);
  chart('Utilization', '%', [['CPU', 1], ['Memory', 6]]);
  if (data.hardware) {
    const pressure = rows.map(([ts], i) => [ts, ...['io', 'mem'].flatMap(resource =>
      ['some', 'full'].map(level => data.hardware[resource + '_psi_' + level + '_pct']?.[i] ?? null))]);
    chart('Resource pressure', '%', [['I/O some', 1], ['I/O full', 2], ['Memory some', 3], ['Memory full', 4]], pressure);
    // Each series is the maximum in the time bucket. A stopped job leaves a gap.
    const memoryChart = (title, fields) => {
      const samples = rows.map(([ts], i) => [ts, ...fields.map(([, key]) => {
        const value = data.hardware[key + '_mib']?.[i];
        return Number.isFinite(value) ? value : null;
      })]);
      chart(title, 'MiB', fields.map(([label], i) => [label, i + 1]), samples);
    };
    memoryChart('Proton Photos memory', [
      ['Total', 'proton_memory'], ['Anonymous', 'proton_anon'],
      ['File cache', 'proton_cache'], ['Peak since start', 'proton_peak']
    ]);
    memoryChart('Proton Photos write cache', [
      ['Pending writes', 'proton_dirty'], ['Writing', 'proton_writeback']
    ]);
    memoryChart('System write cache', [
      ['Pending writes', 'system_dirty'], ['Writing', 'system_writeback']
    ]);
  }
  chart('Battery level', '%', [['Charge', 4], ['Lower limit', 13], ['Upper limit', 14]]);
  chart('Net battery power', 'W', [['Positive while charging', 5]]);
  chart('Wi-Fi', 'MB/s', [['Download', 7], ['Upload', 8]]);
  if (data.wifi) {
    // The host returns one value per time bucket. Missing readings must stay gaps.
    const wifiChart = (title, unit, fields, scale = 1) => {
      const samples = rows.map(([ts], i) => [ts, ...fields.map(([, key]) => {
        const value = data.wifi['wifi_' + key]?.[i];
        return Number.isFinite(value) ? value * scale : null;
      })]);
      chart('Wi-Fi ' + title, unit, fields.map(([label], i) => [label, i + 1]), samples);
    };
    wifiChart('signal', 'dBm', [['Signal', 'signal_dbm']]);
    wifiChart('link rate', 'Mbit/s', [['Receive', 'rx_mbps'], ['Transmit', 'tx_mbps']]);
    wifiChart('power saving', '%', [['Samples enabled', 'power_save']], 100);
    wifiChart('packet drops', 'packets/s', [
      ['Receive', 'rx_dropped_s'], ['Transmit', 'tx_dropped_s'], ['Station RX misc', 'rx_misc_s']
    ]);
    wifiChart('errors', 'errors/s', [['Receive', 'rx_errors_s'], ['Transmit', 'tx_errors_s']]);
    wifiChart('retries and failures', 'events/s', [
      ['TX retries', 'tx_retries_s'], ['TX failed', 'tx_failed_s'], ['Beacon loss', 'beacon_loss_s']
    ]);
  }
  chart('Disk', 'MB/s', [['Read', 9], ['Write', 10]]);
  const slow = (title, unit, label, column) => chart(title, unit, [[label, column]], data.workloads, Math.max(step, 60));
  slow('Container CPU', '%', data.container, 3);
  slow('Container memory', 'MiB', data.container, 4);
  slow('Load average', '', '1 minute', 1);
  slow('Storage', 'GiB', 'Free', 2);
  chart('Sensor', /^cpu\d+$/.test(data.metric) ? '%' : /^policy/.test(data.metric) ? 'MHz' : '°C', [[data.metric, 19]]);
  chart('Memory', 'MiB', [['Cache', 15], ['Swap', 16]]);
  chart('Battery voltage', 'V', [['Voltage', 11]]);
  chart('Battery current', 'A', [['Current', 12]]);
  chart('Power source', '', [['Battery', 25], ['Adapter', 26], ['Charging', 27]]);
  chart('Battery capacity', 'mAh', [['Full', 22], ['Design', 23]]);
  chart('Charge cycles', '', [['Cycles', 21]]);
  chart('Collector CPU', '%', [['CPU', 17]]);
  chart('Collector memory', 'MiB', [['Resident', 18]]);
  if (data.growth?.length) {
    const sizes = data.growth.map(([at, bytes]) => [at, bytes / 1048576]);
    chart('History storage', 'MiB', [['Database', 1]], sizes, Math.max(120, step));
  }
})();
