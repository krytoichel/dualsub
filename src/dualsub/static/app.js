'use strict';
const byId = id => document.getElementById(id);

function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) {
    return 'Длительность недоступна';
  }

  const total = Math.floor(seconds);

  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const remainingSeconds = total % 60;

  const hh = String(hours).padStart(2, '0');
  const mm = String(minutes).padStart(2, '0');
  const ss = String(remainingSeconds).padStart(2, '0');

  if (hours > 0) {
    return `${hh}:${mm}:${ss}`;
  }

  return `${mm}:${ss}`;
}

async function request(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(response.status === 404 ? 'Видео не найдено.' : 'Не удалось получить данные. Попробуйте обновить страницу.');
  return response.json();
}

function card(video) {
  const link = document.createElement('a');
  link.className = 'card';
  link.href = `/watch/${video.id}`;
  link.textContent = video.title;
  link.addEventListener('click', event => {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    watch(video.id);
  });
  return link;
}

async function catalogue() {
  let offset = 0, query = new URLSearchParams(location.search).get('q') || '', generation = 0;
  byId('query').value = query;
  async function load(reset) {
    const current = ++generation;
    if (reset) { offset = 0; byId('videos').replaceChildren(); }
    byId('more').hidden = true;
    byId('catalog-status').textContent = 'Загружаем каталог…';
    try {
      const rows = await request(`/api/videos?limit=12&offset=${offset}&q=${encodeURIComponent(query)}`);
      if (current !== generation) return;
      byId('videos').append(...rows.map(card));
      offset += rows.length;
      
      byId('catalog-status').textContent =
        offset
          ? ''
          : query
            ? 'Ничего не найдено'
            : 'Пока нет доступных фильмов.';

      byId('more').hidden = rows.length < 12;
      if (reset && rows.length && !initialVideo) await watch(rows[0].id);
      if (reset && !rows.length) clearPlayer();
    } catch (error) { if (current === generation) byId('catalog-status').textContent = error.message; }
  }
  byId('search').addEventListener('submit', event => {
    event.preventDefault(); query = byId('query').value.trim();
    initialVideo = null;
    history.replaceState(null, '', query ? `/?q=${encodeURIComponent(query)}` : '/');
    load(true);
  });
  byId('more').addEventListener('click', () => load(false));
  await load(true);
}

let playerController = null, player = null, watchGeneration = 0;
let initialVideo = location.pathname.match(/^\/watch\/(\d+)$/)?.[1] || null;
function clearPlayer() {
  playerController?.abort();
  watchGeneration++;
  if (player) {
    player.destroy(false);
    player = null;
  }
  byId('player').replaceChildren();
  byId('watch').hidden = true;
  byId('watch-content').hidden = true;
  byId('track-status').textContent = '';
}

async function watch(id) {
  clearPlayer();
  const generation = watchGeneration;
  playerController = new AbortController();
  const options = { signal: playerController.signal };
  byId('watch').hidden = false;
  byId('watch-status').textContent = 'Загружаем видео…';
  try {
    const data = await request(`/api/videos/${id}`);
    if (generation !== watchGeneration) return;
    document.querySelectorAll('.card').forEach(link => {
      if (link.getAttribute('href') === `/watch/${id}`) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    });
    document.title = `${data.title} — DualSub`;
    byId('video-title').textContent = data.title;

    byId('video-description').textContent =
      data.description?.trim() || 'Описание отсутствует';

    byId('video-duration').textContent = 'Загрузка…';

    byId('watch-content').hidden = false;
    byId('watch-status').textContent = '';
    if (typeof Artplayer !== 'function') throw new Error('Не удалось загрузить ArtPlayer. Обновите страницу.');
    // Both text layers belong to ArtPlayer, including its fullscreen container.
    const captions = document.createElement('div');
    captions.className = 'captions';
    captions.setAttribute('aria-hidden', 'true');
    const outputs = {};
    for (const kind of ['original', 'translation']) {
      const output = document.createElement('div');
      output.className = `caption ${kind}`;
      captions.append(output);
      outputs[kind] = output;
    }
    player = new Artplayer({
      container: byId('player'),
      url: data.video_url,
      lang: 'ru',
      theme: '#b8ef75',
      autoplay: false,
      playbackRate: true,
      setting: true,
      hotkey: true,
      fullscreen: true,
      fullscreenWeb: true,
      // Native PiP can omit our bilingual layers; use fullscreen instead.
      pip: false,
      moreVideoAttr: { playsInline: true, preload: 'metadata' },
      layers: [{ name: 'dualsub', html: captions,
        style: { position: 'absolute', inset: '0', pointerEvents: 'none' } }],
    });
    const video = player.video;

    const updateDuration = () => {
      byId('video-duration').textContent =
        formatDuration(video.duration);
    };

    video.addEventListener(
      'loadedmetadata',
      updateDuration,
      options
    );

    video.addEventListener(
      'durationchange',
      updateDuration,
      options
    );

    video.addEventListener('error', () => {
      byId('video-duration').textContent =
        'Длительность недоступна';
    }, options);

    if (video.readyState >= 1) {
      updateDuration();
    }

    video.setAttribute('aria-label', 'Видеоплеер');
    const messages = new Map();
    const report = (key, message) => {
      if (message) messages.set(key, message); else messages.delete(key);
      byId('track-status').textContent = [...messages.values()].join('\n');
    };
    video.addEventListener('error', () => { byId('watch-status').textContent = 'Не удалось воспроизвести видео. Проверьте доступность ссылки и поддержку формата браузером.'; }, options);
    const tracks = [];
    for (const kind of ['original', 'translation']) {
      const metadata = data.subtitles.find(track => track.kind === kind);
      const label = kind === 'original' ? 'Оригинальные субтитры' : 'Перевод';
      if (!metadata) { report(kind, `${label}: дорожка пока не добавлена.`); continue; }
      report(kind, `${label}: загрузка…`);
      const element = document.createElement('track');
      element.kind = 'subtitles'; element.label = label; element.srclang = metadata.language;
      element.src = `/api/videos/${id}/subtitles/${kind}`;
      const textTrack = element.track;
      const render = () => {
        const fragment = document.createDocumentFragment();
        for (const cue of Array.from(textTrack.activeCues || [])) {
          if (fragment.childNodes.length) fragment.append(document.createTextNode('\n'));
          // Native WebVTT parsing preserves text and strips cue markup safely.
          fragment.append(document.createTextNode(cue.getCueAsHTML().textContent));
        }
        outputs[kind].replaceChildren(fragment);
      };
      textTrack.addEventListener('cuechange', render, options);
      element.addEventListener('load', () => { textTrack.mode = 'hidden'; report(kind, ''); render(); }, options);
      element.addEventListener('error', () => report(kind, `${label}: не удалось загрузить дорожку.`), options);
      video.append(element);
      textTrack.mode = 'hidden';
      tracks.push(render);
    }
    for (const event of ['timeupdate', 'seeked', 'loadedmetadata', 'pause', 'ended']) video.addEventListener(event, () => tracks.forEach(render => render()), options);
    video.addEventListener('seeking', () => {
      outputs.original.replaceChildren();
      outputs.translation.replaceChildren();
    }, options);
  } catch (error) { if (generation === watchGeneration) byId('watch-status').textContent = error.message; }
}

catalogue();
if (initialVideo) watch(initialVideo);
