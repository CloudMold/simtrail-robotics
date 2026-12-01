import { drawArena, frameAt } from './arena.js';

const $ = (id) => document.getElementById(id);
const words = {
  zh: {
    lab: '机器人任务实验室',
    title: '任务工作台',
    import: '导入回放',
    export: '导出 JSON',
    physics: '物理仿真',
    trajectory: '实际轨迹',
    plan: '当前规划',
    result: '运行结果',
    distance: '行驶距离',
    reached: '到达站点',
    contacts: '碰撞次数',
    mission: '任务配置',
    instruction: '自然语言指令',
    robot: '机器人',
    seed: '世界种子',
    planner: '规划器',
    astar: 'A* 避障规划',
    direct: '直行基线',
    run: '运行任务',
    loadExample: '载入示例回放',
    localGuide: '本地运行指南 ↗',
    examples: '对照回放',
    astarDesc: '跟随规划的避障路线',
    directDesc: '相同场景，直接驶向目标',
    blue: '蓝站',
    amber: '黄站',
    home: '起点',
    ready: '本地服务在线',
    offline: '回放模式',
    checking: '正在连接',
    working: '仿真运行中…',
    recording: '示例回放',
    live: '本次运行',
    file: '已导入回放',
    qlearn: 'Q-learning 策略',
    tracked: 'Q-learning 跟踪候选',
    regressionReport: '导航回归报告',
    duckLab: '机器鸭',
    externalPlanner: '外部规划器',
    externalHint: '正在回放外部规划器的实测记录。要运行新任务，请选择内置规划器。',
    qlearnDesc: '用奖励学习通往目标的路线',
    joints: '查看 12 个关节的实测角度',
    training: '训练网格内探测成功数（学习前 → 学习后）',
    follow: '跟随机器人',
    localHint: '物理计算在本机运行。修改指令、种子或机型后可重新运行。',
    offlineHint: '选机型和规划器可查看预先计算的记录。自定义指令和种子需启动本地服务。',
    go2Missing: '当前本地服务尚未准备 Go2 模型。可先播放下方的 Go2 示例。',
    noTrace: '暂无运行记录',
    samplePrompt: '先去蓝站，再到黄站，最后回家。',
    compiled: '本次轨迹的目标',
    play: '播放',
    pause: '暂停',
    clock: '回放时间',
    rate: '播放速度',
    completed: '已完成',
    collision: '碰撞停止',
    no_path: '无可行路径',
    policy_stalled: '策略停滞',
    pose_or_target_outside_proxy_clearance: '代理网格的安全余量不足以容纳当前姿态或目标，策略停止规划。',
    greedy_policy_cycle: '学习策略反复选择同一段路线，未能找到前往下一站的路径。',
    timeout: '超时',
    fell: '失去平衡',
    failed: '未完成',
    invalidFile: '回放格式无效，或超出可显示范围。',
    requestError: '加载失败',
    loadError: '未能载入示例，可重试或导入回放。',
    invalidGoal: '请输入任务，并将世界种子设为 0 至 9999 的整数。',
    noPrompt: '记录未提供原始指令',
    world: '仿真世界及机器人实际轨迹',
  },
  en: {
    lab: 'Robot mission lab',
    title: 'Mission workspace',
    import: 'Import replay',
    export: 'Export JSON',
    physics: 'Physics simulation',
    trajectory: 'Recorded path',
    plan: 'Active plan',
    result: 'Outcome',
    distance: 'Distance',
    reached: 'Stops reached',
    contacts: 'Contacts',
    mission: 'Mission setup',
    instruction: 'Mission in plain language',
    robot: 'Robot',
    seed: 'World seed',
    planner: 'Planner',
    astar: 'A* pathfinding',
    direct: 'Direct baseline',
    run: 'Run mission',
    loadExample: 'Load recorded example',
    localGuide: 'Local setup guide ↗',
    examples: 'Compare recorded runs',
    astarDesc: 'Follow an obstacle-aware route',
    directDesc: 'Same world, head straight for the goal',
    blue: 'Blue',
    amber: 'Amber',
    home: 'Home',
    ready: 'Local service online',
    offline: 'Replay mode',
    checking: 'Connecting',
    working: 'Simulating…',
    recording: 'Recorded example',
    live: 'Local run',
    file: 'Imported replay',
    qlearn: 'Q-learning policy',
    tracked: 'Q-learning tracking candidate',
    regressionReport: 'Regression report',
    duckLab: 'Duck lab',
    externalPlanner: 'External planner',
    externalHint: 'Viewing a recorded external planner. Select a built-in planner to run a new trial.',
    qlearnDesc: 'Learn a route from navigation rewards',
    joints: 'Inspect 12 measured joint angles',
    training: 'Successful probes on the training grid (before → after)',
    follow: 'Follow robot',
    localHint: 'Physics runs on your machine. Change the mission, seed or robot to run a new trial.',
    offlineHint:
      'Choose a robot and planner to view recorded trials. Start the local service for custom missions and seeds.',
    go2Missing:
      'The local service does not have the Go2 model yet. Its recorded examples are available below.',
    noTrace: 'No run loaded',
    samplePrompt: 'Visit blue, then amber, and return home.',
    compiled: 'Goals in this replay',
    play: 'Play',
    pause: 'Pause',
    clock: 'Replay time',
    rate: 'Playback speed',
    completed: 'Completed',
    collision: 'Collision',
    no_path: 'No path',
    policy_stalled: 'Policy stalled',
    pose_or_target_outside_proxy_clearance:
      'The current pose or target falls outside the proxy grid’s safe clearance. Planning stopped.',
    greedy_policy_cycle:
      'The learned policy cycles through the same route instead of reaching the next stop.',
    timeout: 'Timed out',
    fell: 'Fell',
    failed: 'Incomplete',
    invalidFile: 'Invalid recording or data outside the supported display range.',
    requestError: 'Request failed',
    loadError: 'Could not load the example. Retry or import a replay.',
    invalidGoal: 'Enter a mission and a whole-number seed between 0 and 9999.',
    noPrompt: 'Original instruction not recorded',
    world: 'Simulated world and recorded robot trajectory',
  },
};
const robotNames = { rover: 'Rover', 'rover-wide': 'Rover Wide', go2: 'Unitree Go2' };
const sampleBase = { rover: 'example', 'rover-wide': 'example-wide', go2: 'example-go2' };
const state = {
  run: null,
  source: 'recording',
  time: 0,
  playing: false,
  frame: 0,
  wall: 0,
  mode: 'checking',
  robots: [],
  busy: false,
  selection: 0,
  lang: 'zh',
  sample: true,
};
try {
  state.lang = localStorage.getItem('simtrail-language') === 'en' ? 'en' : 'zh';
} catch {}
const tr = (key) => words[state.lang][key] || key;
const knownGoal = (name) => ['blue', 'amber', 'home'].includes(name);
const isExternal = (name) => typeof name === 'string' && /^external:[a-z0-9][a-z0-9.-]{0,62}$/.test(name);
const number = (n) => Number.isFinite(n) && Math.abs(n) <= 1e8;
const point = (p) => Array.isArray(p) && p.length === 2 && p.every(number);
function validate(run) {
  const w = run?.world,
    m = run?.metrics,
    f = run?.frames;
  const reject = () => {
    throw new Error(tr('invalidFile'));
  };
  if (
    !w ||
    !m ||
    !Object.hasOwn(robotNames, run.robot) ||
    (!['astar', 'direct', 'qlearn', 'qlearn-tracked'].includes(run.planner) && !isExternal(run.planner)) ||
    !Number.isInteger(run.seed) ||
    run.seed < 0 ||
    run.seed > 9999 ||
    !Array.isArray(w.bounds) ||
    w.bounds.length !== 4 ||
    !w.bounds.every(number) ||
    w.bounds[2] <= w.bounds[0] ||
    w.bounds[3] <= w.bounds[1] ||
    !point(w.start) ||
    !w.landmarks ||
    typeof w.landmarks !== 'object' ||
    !['blue', 'amber', 'home'].every((k) => point(w.landmarks[k])) ||
    !Object.keys(w.landmarks).every(knownGoal) ||
    !Array.isArray(w.obstacles) ||
    w.obstacles.length > 200 ||
    !w.obstacles.every((b) => b && [b.x, b.y, b.w, b.h].every(number) && b.w > 0 && b.h > 0) ||
    !Array.isArray(f) ||
    !f.length ||
    f.length > 100000 ||
    !f.every(
      (p, i) => p && [p.t, p.x, p.y, p.yaw].every(number) && p.t >= 0 && (!i || p.t >= f[i - 1].t),
    ) ||
    !Array.isArray(run.goals) ||
    !run.goals.length ||
    run.goals.length > 64 ||
    !run.goals.every(knownGoal) ||
    typeof m.success !== 'boolean' ||
    !number(m.distance_m) ||
    m.distance_m < 0 ||
    !number(m.sim_seconds) ||
    m.sim_seconds < 0 ||
    !Number.isInteger(m.collisions) ||
    m.collisions < 0 ||
    !Array.isArray(m.reached) ||
    m.reached.length > run.goals.length ||
    !m.reached.every(knownGoal)
  )
    reject();
  if (
    run.route_events !== undefined &&
    (!Array.isArray(run.route_events) ||
      run.route_events.length > 2000 ||
      !run.route_events.every(
        (e) =>
          e &&
          number(e.t) &&
          Array.isArray(e.waypoints) &&
          e.waypoints.length <= 5000 &&
          e.waypoints.every(point),
      ))
  )
    reject();
  if (
    run.joint_names !== undefined &&
    (!Array.isArray(run.joint_names) ||
      run.joint_names.length !== 12 ||
      !run.joint_names.every((s) => typeof s === 'string' && s.length <= 40))
  )
    reject();
  if (
    f.some(
      (p) =>
        p.joints_rad !== undefined &&
        (!Array.isArray(p.joints_rad) || p.joints_rad.length !== 12 || !p.joints_rad.every(number)),
    )
  )
    reject();
  return run;
}
function message(text = '') {
  $('notice').hidden = !text;
  $('notice').textContent = text;
}
function titleFor(run) {
  return robotNames[run.robot] + ' · ' + (state.lang === 'zh' ? '种子 ' : 'Seed ') + run.seed;
}
function paint() {
  drawArena(
    $('map'),
    state.run,
    state.time,
    words[state.lang],
    $('camera').getAttribute('aria-pressed') === 'true',
  );
}
function showTime() {
  $('elapsed').textContent = state.time.toFixed(1) + ' s';
  $('time').value = state.time;
  $('play-sign').textContent = state.playing ? 'Ⅱ' : '▶';
  $('play').setAttribute('aria-label', tr(state.playing ? 'pause' : 'play'));
  if (state.run?.joint_names && $('joint-panel').open) {
    const index = frameAt(state.run.frames, state.time).index;
    const joints = state.run.frames[index].joints_rad;
    Array.from($('joint-grid').children).forEach((el, i) => {
      el.lastChild.textContent = joints ? ((joints[i] * 180) / Math.PI).toFixed(1) + '°' : '—';
    });
  }
  paint();
}
function updatePanel() {
  const online = state.mode === 'online',
    available = state.robots.includes($('robot').value);
  $('mode').textContent = tr(online ? 'ready' : state.mode === 'checking' ? 'checking' : 'offline');
  $('mode').classList.toggle('online', online);
  $('prompt').readOnly = !online;
  $('seed').readOnly = !online;
  $('robot').disabled = $('planner').disabled = state.busy;
  const importedCandidate = state.source === 'file' && state.run?.planner === 'qlearn-tracked';
  $('tracked-planner').hidden = !online && !importedCandidate;
  $('tracked-planner').disabled = !online;
  const external = isExternal($('planner').value);
  const importedOption = $('external-planner');
  if (importedOption) {
    const revision = state.run?.planner_source?.revision;
    importedOption.textContent = tr('externalPlanner') + ' · ' + importedOption.value.slice(9)
      + (typeof revision === 'string' ? ' · ' + revision : '');
  }
  $('run').disabled = state.busy || state.mode === 'checking' || (online && !available)
    || (!online && $('planner').value === 'qlearn-tracked') || external;
  $('run').textContent = tr(state.busy ? 'working' : online ? 'run' : 'loadExample');
  $('hint').textContent = tr(external ? 'externalHint' : online ? (available ? 'localHint' : 'go2Missing') : 'offlineHint');
  const run = state.run;
  $('stage-name').textContent = run ? titleFor(run) : tr('noTrace');
  $('source').textContent = run ? tr(state.source) : '—';
  $('targets').textContent = run ? tr('compiled') + ' · ' + run.goals.map((k) => tr(k)).join(' → ') : '';
  $('play').disabled = $('time').disabled = $('export').disabled = !run;
  if (run) {
    const m = run.metrics;
    $('result').textContent = tr(
      m.success ? 'completed' : Object.hasOwn(words.en, m.reason) ? m.reason : 'failed',
    );
    $('result').className = m.success ? 'pass' : 'fail';
    $('distance').textContent = m.distance_m.toFixed(2) + ' m';
    $('reached').textContent = m.reached.length + ' / ' + run.goals.length;
    $('contacts').textContent = m.collisions;
    const end = run.frames.at(-1).t;
    $('duration').textContent = end.toFixed(1) + ' s';
    $('time').max = end;
    const probes = run.learning?.targets;
    const hasProbes =
      Array.isArray(probes) &&
      probes.length > 0 &&
      probes.length <= 64 &&
      probes.every(
        (s) =>
          s &&
          [s.before_successes, s.after_successes, s.probe_starts].every(
            (n) => Number.isInteger(n) && n >= 0,
          ),
      );
    $('training').hidden = !hasProbes;
    const detail = run.learning?.failure_detail;
    const knownFailure = ['pose_or_target_outside_proxy_clearance', 'greedy_policy_cycle'].includes(
      detail,
    );
    $('failure-detail').hidden = !knownFailure;
    $('failure-detail').textContent = knownFailure ? tr(detail) : '';
    if (hasProbes) {
      const total = (key) => probes.reduce((sum, s) => sum + s[key], 0);
      $('training').textContent =
        tr('training') +
        ' · ' +
        total('before_successes') +
        ' → ' +
        total('after_successes') +
        ' / ' +
        total('probe_starts');
    }
  }
  document.querySelectorAll('[data-example]').forEach((b) => {
    b.setAttribute(
      'aria-pressed',
      String(
        state.source === 'recording' &&
          run?.planner === b.dataset.example &&
          run?.robot === $('robot').value,
      ),
    );
    b.disabled = state.busy;
  });
  showTime();
}
function setLang(lang) {
  state.lang = lang;
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  try {
    localStorage.setItem('simtrail-language', lang);
  } catch {}
  document.querySelectorAll('[data-i]').forEach((n) => {
    n.textContent = tr(n.dataset.i);
  });
  $('lang').textContent = lang === 'zh' ? 'English' : '中文';
  $('map').setAttribute('aria-label', tr('world'));
  $('time').setAttribute('aria-label', tr('clock'));
  $('speed').setAttribute('aria-label', tr('rate'));
  if (Object.values(words).some((w) => w.samplePrompt === $('prompt').value) || !$('prompt').value)
    $('prompt').value = tr('samplePrompt');
  updatePanel();
}
function stop() {
  state.playing = false;
  cancelAnimationFrame(state.frame);
  state.wall = 0;
}
function tick(now) {
  if (!state.playing || !state.run) return;
  if (state.wall) state.time += Math.min(0.2, (now - state.wall) / 1000) * Number($('speed').value);
  state.wall = now;
  const end = state.run.frames.at(-1).t;
  if (state.time >= end) {
    state.time = end;
    stop();
  }
  showTime();
  if (state.playing) state.frame = requestAnimationFrame(tick);
}
function play() {
  if (!state.run) return;
  if (state.playing) {
    stop();
    showTime();
    return;
  }
  if (state.time >= state.run.frames.at(-1).t) state.time = 0;
  state.playing = true;
  state.wall = 0;
  state.frame = requestAnimationFrame(tick);
  showTime();
}
function install(run, source, originalJson) {
  validate(run);
  stop();
  state.run = run;
  // Retain the producer's number encoding (e.g. 0.0) for CLI fingerprint verification.
  state.originalJson = originalJson;
  state.source = source;
  state.time = 0;
  $('joint-panel').hidden = !(Array.isArray(run.joint_names) && run.frames[0].joints_rad);
  $('joint-grid').replaceChildren();
  for (const name of run.joint_names || []) {
    const cell = document.createElement('div'),
      label = document.createElement('span'),
      value = document.createElement('b');
    label.textContent = name;
    cell.append(label, value);
    $('joint-grid').append(cell);
  }
  $('robot').value = run.robot;
  $('external-planner')?.remove();
  if (isExternal(run.planner)) {
    const option = document.createElement('option');
    option.id = 'external-planner';
    option.value = run.planner;
    option.disabled = true;
    $('planner').append(option);
  }
  $('planner').value = run.planner;
  $('seed').value = run.seed;
  if (source !== 'live') {
    const prompt =
      typeof run.prompt === 'string'
        ? run.prompt
        : typeof run.mission?.prompt === 'string'
          ? run.mission.prompt
          : '';
    $('prompt').value = source === 'recording' ? tr('samplePrompt') : prompt;
    $('prompt').placeholder = tr('noPrompt');
  }
  updatePanel();
}
async function example(planner, robot = $('robot').value) {
  const stem = sampleBase[robot];
  if (!stem) return;
  const filename =
    (stem === 'example' && planner === 'astar'
      ? 'example-run'
      : stem + (planner === 'astar' ? '' : '-' + planner)) + '.json';
  const token = ++state.selection;
  message();
  try {
    const response = await fetch('./' + filename);
    if (!response.ok) throw Error();
    const raw = await response.text();
    const run = JSON.parse(raw);
    if (token !== state.selection) return;
    install(run, 'recording', raw);
    const url = new URL(location.href);
    url.searchParams.set('robot', robot);
    url.searchParams.set('planner', planner);
    try {
      history.replaceState(null, '', url);
    } catch {}
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) play();
  } catch {
    if (token === state.selection) message(tr('loadError'));
  }
}
async function detect() {
  try {
    if (location.hostname.endsWith('.github.io')) throw Error();
    const r = await fetch('/api/status', { signal: AbortSignal.timeout(2500) });
    if (!r.ok) throw Error();
    const data = await r.json();
    if (!Array.isArray(data.robots) || !data.robots.includes('rover')) throw Error();
    state.robots = data.robots;
    state.mode = 'online';
  } catch {
    state.mode = 'offline';
  }
  updatePanel();
}
$('config').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  message();
  if (state.busy) return;
  if (isExternal($('planner').value)) return;
  if (state.mode !== 'online') {
    await example($('planner').value);
    return;
  }
  const seed = $('seed').valueAsNumber,
    prompt = $('prompt').value.trim();
  if (!prompt || !Number.isInteger(seed) || seed < 0 || seed > 9999) {
    message(tr('invalidGoal'));
    return;
  }
  const token = ++state.selection;
  const body = { prompt, seed, robot: $('robot').value, planner: $('planner').value };
  state.busy = true;
  updatePanel();
  try {
    const res = await fetch('/api/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(180000),
    });
    const raw = await res.text();
    const data = JSON.parse(raw);
    if (!res.ok)
      throw new Error(
        typeof data.error === 'string' ? data.error : tr('requestError') + ' (' + res.status + ')',
      );
    if (token !== state.selection) return;
    install(data, 'live', raw);
    play();
  } catch (error) {
    if (token === state.selection) message(String(error.message || error));
  } finally {
    state.busy = false;
    updatePanel();
  }
});
document
  .querySelectorAll('[data-example]')
  .forEach((b) => b.addEventListener('click', () => example(b.dataset.example)));
$('lang').addEventListener('click', () => setLang(state.lang === 'zh' ? 'en' : 'zh'));
$('robot').addEventListener('change', updatePanel);
$('planner').addEventListener('change', updatePanel);
$('play').addEventListener('click', play);
$('camera').addEventListener('click', (e) => {
  const b = e.currentTarget;
  b.setAttribute('aria-pressed', String(b.getAttribute('aria-pressed') !== 'true'));
  paint();
});
$('joint-panel').addEventListener('toggle', showTime);
$('time').addEventListener('input', () => {
  stop();
  state.time = Number($('time').value);
  showTime();
});
$('import').addEventListener('click', () => $('file').click());
$('file').addEventListener('change', async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const token = ++state.selection;
  try {
    if (file.size > 10 * 1024 * 1024) throw Error();
    const raw = await file.text();
    const run = JSON.parse(raw);
    if (token !== state.selection) return;
    install(run, 'file', raw);
    message();
  } catch {
    if (token === state.selection) message(tr('invalidFile'));
  } finally {
    e.target.value = '';
  }
});
$('export').addEventListener('click', () => {
  if (!state.run) return;
  const url = URL.createObjectURL(new Blob([state.originalJson], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download =
    'simtrail-' + state.run.robot + '-' + state.run.seed + '-' + state.run.planner + '.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden && state.playing) {
    stop();
    showTime();
  }
});
new ResizeObserver(paint).observe($('viewport'));
const query = new URLSearchParams(location.search);
const initialRobot = Object.hasOwn(sampleBase, query.get('robot')) ? query.get('robot') : 'rover';
const initialPlanner = ['astar', 'qlearn', 'direct'].includes(query.get('planner'))
  ? query.get('planner')
  : 'astar';
setLang(state.lang);
detect();
example(initialPlanner, initialRobot);
