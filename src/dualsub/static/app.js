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

async function request(url, options) {
  const response = await fetch(url, options);
  if (response.status === 204) return;
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    if (response.status === 401 && !url.startsWith('/api/auth/')) {
      clearPlayer();
      showAuth(false);
    }
    if (response.status === 404) throw new Error('Видеоматериал не найден');
    throw new Error(typeof body.detail === 'string' ? body.detail : 'Не удалось выполнить запрос.');
  }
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
let account = null, selected = null;
let pendingSave = Promise.resolve();
const libraryPage = location.pathname === '/favorites';
let initialVideo = location.pathname.match(/^\/watch\/(\d+)$/)?.[1] || null;
function clearPlayer() {
  selected = null;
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
  byId('progress-status').textContent = '';
  byId('favorite').hidden = true;
  byId('player').hidden = true;
  byId('preferences').hidden = true;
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
    selected = data;
    document.querySelectorAll('.card').forEach(link => {
      if (link.getAttribute('href') === `/watch/${id}`) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    });
    document.title = `${data.title} — DualSub`;
    byId('video-title').textContent = data.title;

    byId('video-description').textContent =
      data.description?.trim() || 'Описание отсутствует';

    byId('video-duration').textContent = data.duration_seconds == null
      ? 'Загрузка…' : formatDuration(data.duration_seconds);

    byId('watch-content').hidden = false;
    byId('watch-status').textContent = '';
    byId('edit-video').hidden = !account?.is_admin;
    byId('upload-track').hidden = !account?.is_admin;
    byId('play-login').hidden = !!account;
    const kinds = ['original', 'translation'];
    const missing = kinds.some(kind => !data.subtitles.some(track => track.kind === kind));
    const blocked = 'Двойные субтитры недоступны: проверьте дорожки';
    if (account) {
      await pendingSave;
      const state = await request('/api/me/videos/' + id);
      if (generation !== watchGeneration) return;
      updateFavorite(state.favorite);
      data.position = state.position;
    }
    if (!account || missing) {
      if (account) byId('track-status').textContent = blocked;
      if (data.duration_seconds == null) {
        // Legacy catalogue records have no stored duration.
        const preview = document.createElement('video');
        preview.preload = 'metadata';
        preview.addEventListener('loadedmetadata', () => {
          byId('video-duration').textContent = formatDuration(preview.duration);
        }, options);
        preview.addEventListener('error', () => {
          byId('video-duration').textContent = 'Длительность недоступна';
        }, options);
        preview.src = data.video_url;
        options.signal.addEventListener('abort', () => preview.removeAttribute('src'));
      }
      return;
    }
    if (typeof Artplayer !== 'function') throw new Error('Не удалось загрузить ArtPlayer. Обновите страницу.');
    // Both text layers belong to ArtPlayer, including its fullscreen container.
    const captions = document.createElement('div');
    captions.className = 'captions';
    captions.setAttribute('aria-hidden', 'true');
    const outputs = {};
    for (const kind of kinds) {
      const output = document.createElement('div');
      output.className = `caption ${kind}`;
      captions.append(output);
      outputs[kind] = output;
    }
    function applyPreferences() {
      for (const [kind, output] of Object.entries(outputs)) {
        output.hidden = !byId('show-' + kind).checked;
        output.style.fontSize = byId('font-size').value + 'px';
      }
    }
    byId('preferences').addEventListener('change', applyPreferences, options);
    applyPreferences();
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
    let restored = false;
    let loaded = 0;
    function revealPlayer() {
      if (!restored || loaded !== kinds.length || options.signal.aborted) return;
      byId('preferences').hidden = false;
      byId('player').hidden = false;
      byId('track-status').textContent = '';
      player.resize?.();
    }
    function failPlayback(message) {
      if (options.signal.aborted) return;
      playerController.abort();
      video.pause();
      player.destroy(false);
      player = null;
      byId('player').hidden = byId('preferences').hidden = true;
      byId('track-status').textContent = message;
    }
    byId('track-status').textContent = 'Загружаем видео и дорожки…';
    video.addEventListener('play', () => {
      if (!restored || loaded !== kinds.length) video.pause();
    }, options);
    video.addEventListener('pause', () => {
      if (!restored || loaded !== kinds.length || video.ended) return;
      const position = video.currentTime;
      const status = byId('progress-status');
      status.textContent = 'Сохраняем позицию…';
      pendingSave = pendingSave.then(async () => {
        try {
          await request('/api/me/progress/' + id, {
            method: 'PUT', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({position}), keepalive: true
          });
          if (!options.signal.aborted) status.textContent = 'Позиция сохранена · ' + formatDuration(position);
        } catch (error) {
          if (!options.signal.aborted) status.textContent = error.message;
        }
      });
    }, options);

    const updateDuration = () => {
      byId('video-duration').textContent =
        formatDuration(video.duration);
      if (!restored && video.readyState >= 1) {
        restored = true;
        if (data.position > 0 && data.position < video.duration) {
          video.currentTime = data.position;
          byId('progress-status').textContent = 'Продолжить с ' + formatDuration(data.position);
        }
        revealPlayer();
      }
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
    video.addEventListener('error', () => failPlayback('Видео недоступно'), options);
    const tracks = [];
    for (const kind of kinds) {
      const metadata = data.subtitles.find(track => track.kind === kind);
      const label = kind === 'original' ? 'Оригинальные субтитры' : 'Перевод';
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
      element.addEventListener('load', () => {
        if (!textTrack.cues?.length) return failPlayback(blocked);
        loaded++;
        render();
        revealPlayer();
      }, options);
      element.addEventListener('error', () => failPlayback(blocked), options);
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

async function refreshLibrary() {
  const list = byId('saved-videos');
  try {
    const rows = await request('/api/me/favorites');
    list.replaceChildren(...rows.map(card));
    if (!rows.length) list.textContent = 'В избранном пока нет видео';
  } catch (error) { list.textContent = error.message; }
}

function updateFavorite(value) {
  const button = byId('favorite');
  button.hidden = false;
  button.setAttribute('aria-pressed', String(value));
  button.textContent = value ? 'Удалить из избранного' : 'В избранное';
}
byId('favorite').onclick = async event => {
  const button = event.currentTarget;
  const id = selected.id;
  button.disabled = true;
  try {
    const method = button.getAttribute('aria-pressed') === 'true' ? 'DELETE' : 'PUT';
    const state = await request('/api/me/favorites/' + id, {method});
    if (selected?.id === id) updateFavorite(state.favorite);
    if (libraryPage) await refreshLibrary();
  } catch (error) { byId('notice').textContent = error.message; }
  finally { button.disabled = false; }
};

byId('upload-track').onclick = () => {
  byId('track-form').reset();
  byId('upload-status').textContent = '';
  byId('track-dialog').showModal();
};
byId('track-form').onsubmit = async event => {
  event.preventDefault();
  const fields = event.target.elements;
  const kind = fields.kind.value;
  const file = fields.track.files[0];
  const status = byId('upload-status');
  if (!file) { status.textContent = 'Выберите файл субтитров'; return; }
  if (!kind) { status.textContent = 'Выберите язык дорожки'; return; }
  const id = selected.id;
  byId('submit-track').disabled = true;
  try {
    const content = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer());
    const language = kind === 'original' ? 'en' : 'ru';
    await request('/api/videos/' + id + '/subtitles/' + kind, {
      method: 'PUT', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({language, content})
    });
    byId('track-dialog').close();
    byId('notice').textContent = 'Дорожка сохранена';
    if (selected?.id === id) await watch(id);
  } catch (error) {
    status.textContent = error instanceof TypeError ? 'Некорректный файл WebVTT' : error.message;
  } finally { byId('submit-track').disabled = false; }
};

function showAuth(registering) {
  const form = byId('credentials');
  form.dataset.action = registering ? 'register' : 'login';
  form.elements.password.value = '';
  form.elements.password.autocomplete = registering ? 'new-password' : 'current-password';
  byId('auth-title').textContent = registering ? 'Регистрация' : 'Вход';
  byId('auth-submit').textContent = registering ? 'Зарегистрироваться' : 'Войти';
  byId('switch-auth').textContent = registering ? 'Войти' : 'Регистрация';
  byId('auth-status').textContent = registering ? 'Пароль от 8 символов' : '';
  if (!byId('auth').open) byId('auth').showModal();
}

byId('register').onclick = () => showAuth(true);
byId('login').onclick = byId('play-login').onclick = () => showAuth(false);
byId('switch-auth').onclick = () => showAuth(byId('credentials').dataset.action === 'login');
document.querySelectorAll('[data-close]').forEach(button => {
  button.onclick = () => button.closest('dialog').close();
});
byId('auth').onclose = () => byId('credentials').reset();

byId('credentials').onsubmit = async event => {
  event.preventDefault();
  const form = event.target;
  const action = form.dataset.action;
  byId('auth-submit').disabled = true;
  try {
    const result = await request('/api/auth/' + action, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(Object.fromEntries(new FormData(form)))
    });
    if (action === 'register') {
      showAuth(false);
      byId('auth-status').textContent = result.message;
      form.elements.password.focus();
    } else {
      location.assign(selected ? '/watch/' + selected.id : location.href);
    }
  } catch (error) {
    byId('auth-status').textContent = error.message;
  } finally {
    byId('auth-submit').disabled = false;
  }
};

byId('logout').onclick = async () => {
  try {
    await pendingSave;
    await request('/api/auth/logout', {method: 'POST'});
    clearPlayer();
    location.replace('/');
  } catch (error) { byId('notice').textContent = error.message; }
};

function openEditor(video) {
  const form = byId('video-form');
  form.reset();
  form.dataset.id = video?.id || '';
  form.elements.namedItem('title').value = video?.title || '';
  form.elements.description.value = video?.description || '';
  byId('editor-title').textContent = video ? 'Редактировать видео' : 'Добавить видео';
  byId('file-label').textContent = video ? 'Заменить MP4 (необязательно, H.264/AAC)' : 'Файл MP4 (H.264/AAC)';
  byId('editor-status').textContent = '';
  byId('editor').showModal();
}
byId('add-video').onclick = () => openEditor(null);
byId('edit-video').onclick = () => openEditor(selected);
byId('video-form').onsubmit = async event => {
  event.preventDefault();
  const form = event.target;
  const id = form.dataset.id;
  const data = new FormData(form);
  if (!data.get('file').name) data.delete('file');
  const status = byId('editor-status');
  if (!data.get('title').trim() || !data.get('description').trim() || (!id && !data.has('file'))) {
    status.textContent = 'Заполните обязательные поля';
    return;
  }
  byId('save-video').disabled = true;
  status.textContent = 'Сохраняем видео…';
  try {
    const saved = await request('/api/admin/videos' + (id ? '/' + id : ''), {
      method: id ? 'PUT' : 'POST', body: data
    });
    location.assign('/watch/' + saved.id);
  } catch (error) {
    status.textContent = error.message;
  } finally { byId('save-video').disabled = false; }
};

async function session() {
  const response = await fetch('/api/auth/me', {cache: 'no-store'});
  if (response.status === 401) return null;
  if (!response.ok) throw new Error('Не удалось проверить сеанс');
  return response.json();
}

async function start() {
  try { account = await session(); }
  catch (error) { byId('notice').textContent = error.message; }
  byId('login').hidden = byId('register').hidden = !!account;
  byId('logout').hidden = !account;
  byId('library-link').hidden = !account;
  byId('add-video').hidden = !account?.is_admin;
  if (account) {
    byId('identity').textContent = (account.is_admin ? 'Администратор · ' : '') + account.email;
  } else if (initialVideo || libraryPage) {
    showAuth(false);
  }
  if (libraryPage) {
    byId('search').hidden = byId('catalog').hidden = true;
    byId('library').hidden = false;
    if (account) await refreshLibrary();
    return;
  }
  catalogue();
  if (initialVideo) watch(initialVideo);
}
window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
document.addEventListener('visibilitychange', async () => {
  if (!document.hidden) {
    try {
      if ((await session())?.email !== account?.email) location.reload();
    } catch (error) { byId('notice').textContent = error.message; }
  }
});
start();
