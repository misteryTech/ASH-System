/**
 * Queue display board (templates/shop/queue_display.html), for a TV in the
 * store. Reads shop:queue_state every 3 seconds. When a number is called
 * (a cashier presses Call or opens the order at the POS) it is shown full
 * screen, with a chime and a spoken announcement.
 * Waiting-area videos (Administration → Shop Page) play one after another
 * in a loop; their sound pauses while a number is announced. Changes the
 * administrator makes are picked up within seconds, without reloading (so
 * the TV stays full screen).
 */
(function () {
  "use strict";

  const config = JSON.parse(document.getElementById("qd-config").textContent);
  const el = (id) => document.getElementById(id);
  const INTERVAL = 3000;
  let calls = null; // {code: calledAt} last seen; null until the first load
  let shown = { serving: [], waiting: [], done: [] };
  let soundOn = false;
  const queue = []; // numbers waiting to be announced
  let announcing = false;

  // ---------- waiting-area videos ----------
  let videoBox = el("qd-video");
  let playlist = config.videos || [];
  let current = -1;
  let player = null; // {mute(on), play()} for the item playing now
  let ytReady = null;

  function loadYouTube() {
    if (!ytReady) {
      ytReady = new Promise((resolve) => {
        window.onYouTubeIframeAPIReady = resolve;
        const s = document.createElement("script");
        s.src = "https://www.youtube.com/iframe_api";
        s.onerror = () => resolve(null);
        document.head.append(s);
      });
    }
    return ytReady;
  }

  const wantSound = () => config.videoSound && soundOn;

  function setPlaylist(videos, sound) {
    playlist = videos;
    config.videoSound = sound;
    document.querySelector(".qd").classList.toggle("has-video", playlist.length > 0);
    if (playlist.length && !videoBox) {
      videoBox = document.createElement("section");
      videoBox.className = "qd-video";
      videoBox.id = "qd-video";
      document.querySelector(".qd-cols").prepend(videoBox);
    }
    if (!playlist.length && videoBox) {
      videoBox.remove();
      videoBox = null;
    }
    player = null;
    current = -1;
    playNext();
  }

  function playNext() {
    if (!videoBox || !playlist.length) return;
    current = (current + 1) % playlist.length;
    const item = playlist[current];
    videoBox.replaceChildren();
    player = null;
    if (item.type === "file") {
      const v = document.createElement("video");
      v.src = item.src;
      v.autoplay = true;
      v.muted = !wantSound();
      v.playsInline = true;
      v.loop = playlist.length === 1;
      v.addEventListener("ended", playNext);
      v.addEventListener("error", () => setTimeout(playNext, 3000)); // skip a broken file
      videoBox.append(v);
      v.play().catch(() => {
        v.muted = true;
        v.play().catch(() => {});
      });
      player = { mute: (on) => (v.muted = on || !wantSound()), play: () => v.play().catch(() => {}) };
    } else {
      const holder = document.createElement("div");
      videoBox.append(holder);
      loadYouTube().then(() => {
        if (!window.YT || !window.YT.Player) return setTimeout(playNext, 10000); // offline: try the next one
        const yt = new window.YT.Player(holder, {
          videoId: item.id,
          playerVars: { autoplay: 1, mute: 1, controls: 0, rel: 0, playsinline: 1, modestbranding: 1, loop: playlist.length === 1 ? 1 : 0, playlist: item.id },
          events: {
            onReady: (e) => {
              if (wantSound()) e.target.unMute();
              e.target.playVideo();
            },
            onStateChange: (e) => {
              if (e.data === window.YT.PlayerState.ENDED && playlist.length > 1) playNext();
            },
            onError: () => setTimeout(playNext, 3000),
          },
        });
        player = {
          mute: (on) => (on || !wantSound() ? yt.mute && yt.mute() : yt.unMute && yt.unMute()),
          play: () => yt.playVideo && yt.playVideo(),
        };
      });
    }
  }

  // ---------- clock ----------
  function tick() {
    const now = new Date();
    el("qd-clock").textContent = now.toLocaleTimeString("en-PH", { hour: "numeric", minute: "2-digit" });
    el("qd-date").textContent = now.toLocaleDateString("en-PH", { weekday: "long", month: "long", day: "numeric" });
  }
  tick();
  setInterval(tick, 1000);

  // ---------- start (sound needs one click; full screen is optional) ----------
  function start() {
    soundOn = true;
    el("qd-start").remove();
    const root = document.documentElement;
    if (root.requestFullscreen) root.requestFullscreen().catch(() => {});
    if ("speechSynthesis" in window) window.speechSynthesis.getVoices();
    if (player) {
      player.mute(false); // the click allows sound, if the administrator turned it on
      player.play();
    }
  }
  el("qd-start").addEventListener("click", start);
  el("qd-start").addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") start();
  });

  // ---------- announcements ----------
  function chime() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      [659, 880, 1047].forEach((f, i) => {
        const o = ctx.createOscillator();
        const g = ctx.createGain();
        o.frequency.value = f;
        const t = ctx.currentTime + i * 0.22;
        g.gain.setValueAtTime(0.0001, t);
        g.gain.exponentialRampToValueAtTime(0.35, t + 0.03);
        g.gain.exponentialRampToValueAtTime(0.0001, t + 0.6);
        o.connect(g).connect(ctx.destination);
        o.start(t);
        o.stop(t + 0.65);
      });
      setTimeout(() => ctx.close(), 1500);
    } catch (e) {
      /* no sound available */
    }
  }

  function speak(code) {
    if (!("speechSynthesis" in window)) return;
    const words = `Order number ${parseInt(code, 10)}, please proceed to the counter.`;
    const say = new SpeechSynthesisUtterance(words);
    say.rate = 0.9;
    window.speechSynthesis.speak(say);
  }

  function announceNext() {
    if (announcing || !queue.length) return;
    announcing = true;
    const code = queue.shift();
    el("qd-call-num").textContent = `#${code}`;
    el("qd-call").classList.add("show");
    if (player) player.mute(true);
    if (soundOn) {
      chime();
      setTimeout(() => speak(code), 700);
    }
    setTimeout(() => {
      el("qd-call").classList.remove("show");
      announcing = false;
      if (player && !queue.length) player.mute(false);
      setTimeout(announceNext, 400);
    }, 6000);
  }

  // ---------- board ----------
  function fill(id, codes, previous) {
    const box = el(id);
    if (!codes.length) {
      box.replaceChildren(Object.assign(document.createElement("div"), { className: "qd-empty", textContent: "—" }));
      return;
    }
    box.replaceChildren(
      ...codes.map((code) => {
        const n = document.createElement("div");
        n.className = "qd-num" + (previous.includes(code) ? "" : " qd-new");
        n.textContent = code;
        return n;
      })
    );
  }

  function render(state) {
    const serving = state.serving.map((s) => s.code);
    fill("qd-serving", serving, shown.serving);
    fill("qd-waiting", state.waiting, shown.waiting);
    fill("qd-done", state.done, shown.done);
    shown = { serving, waiting: state.waiting, done: state.done };
    const total = serving.length + state.waiting.length;
    el("qd-count").textContent = total ? `${total} order${total === 1 ? "" : "s"} in the queue` : "No one waiting";

    const now = {};
    state.serving.forEach((s) => (now[s.code] = s.calledAt));
    if (calls !== null) {
      // Newly called, or called again (a newer call time): announce, oldest call first.
      state.serving
        .filter((s) => calls[s.code] !== s.calledAt)
        .sort((a, b) => (a.calledAt < b.calledAt ? -1 : 1))
        .forEach((s) => queue.push(s.code));
      announceNext();
    }
    calls = now;
  }

  function load() {
    fetch(config.stateUrl, { cache: "no-store" })
      .then((r) => {
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then((state) => {
        el("qd-offline").style.display = "none";
        if (state.videosVersion && state.videosVersion !== config.videosVersion) {
          config.videosVersion = state.videosVersion;
          setPlaylist(state.videos || [], state.videoSound);
        }
        render(state);
      })
      .catch(() => {
        el("qd-offline").style.display = "block";
      });
  }

  playNext();
  load();
  setInterval(load, INTERVAL);
})();
