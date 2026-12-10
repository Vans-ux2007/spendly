// main.js — students will add JavaScript here as features are built

// ------------------------------------------------------------------
// Landing page video modal
// ------------------------------------------------------------------
(function () {
    var modal = document.getElementById('video-modal');
    if (!modal) return;

    var frameBox = document.getElementById('video-modal-frame');
    var closeBtn = modal.querySelector('.video-modal-close');
    var openers = document.querySelectorAll('[data-video-open]');
    var STORE_KEY = 'spendlyVideoTime';
    var lastOpener = null;
    var player = null;
    var apiRequested = false;
    var apiCallbacks = [];

    function getVideoId(url) {
        var m = /\/embed\/([^?&#\/]+)/.exec(url || '');
        return m ? m[1] : '';
    }

    function readSavedTime() {
        try {
            return parseInt(sessionStorage.getItem(STORE_KEY), 10) || 0;
        } catch (err) {
            return 0;
        }
    }

    function saveTime(seconds) {
        try {
            sessionStorage.setItem(STORE_KEY, String(Math.floor(seconds)));
        } catch (err) { /* storage unavailable: resume position is not kept */ }
    }

    function clearSavedTime() {
        try {
            sessionStorage.removeItem(STORE_KEY);
        } catch (err) { /* ignore */ }
    }

    // Loads the YouTube IFrame API the first time the modal opens.
    function loadApi(callback) {
        if (window.YT && window.YT.Player) return callback();
        apiCallbacks.push(callback);
        if (apiRequested) return;
        apiRequested = true;

        var previous = window.onYouTubeIframeAPIReady;
        window.onYouTubeIframeAPIReady = function () {
            if (typeof previous === 'function') previous();
            apiCallbacks.splice(0).forEach(function (cb) { cb(); });
        };

        var tag = document.createElement('script');
        tag.src = 'https://www.youtube.com/iframe_api';
        document.head.appendChild(tag);
    }

    function createPlayer() {
        if (modal.hidden || player) return;

        var mount = document.createElement('div');
        frameBox.appendChild(mount);

        var playerVars = {
            autoplay: 1,
            rel: 0,
            playsinline: 1,
            start: readSavedTime()
        };
        if (location.protocol === 'http:' || location.protocol === 'https:') {
            playerVars.origin = location.origin;
        }

        player = new YT.Player(mount, {
            videoId: getVideoId(modal.getAttribute('data-video-src')),
            playerVars: playerVars
        });
    }

    // Fully stops and removes the video (used when the modal is closed).
    function destroyPlayer() {
        if (player && typeof player.destroy === 'function') player.destroy();
        player = null;
        frameBox.innerHTML = '';
    }

    // Pauses the video and remembers the timestamp (used when the page is left).
    function pauseAndRemember() {
        if (modal.hidden || !player || typeof player.getCurrentTime !== 'function') return;
        player.pauseVideo();
        saveTime(player.getCurrentTime());
    }

    function openModal(opener) {
        if (!modal.hidden) return;
        lastOpener = opener || null;

        modal.hidden = false;
        document.documentElement.classList.add('modal-open');
        closeBtn.focus();

        loadApi(createPlayer);
    }

    function closeModal() {
        if (modal.hidden) return;

        destroyPlayer();
        clearSavedTime();

        modal.hidden = true;
        document.documentElement.classList.remove('modal-open');
        if (lastOpener) lastOpener.focus();
        lastOpener = null;
    }

    openers.forEach(function (el) {
        el.addEventListener('click', function (e) {
            e.preventDefault();
            openModal(el);
        });
    });

    closeBtn.addEventListener('click', closeModal);

    // Click on the dark backdrop (not on the dialog) closes the modal.
    modal.addEventListener('click', function (e) {
        if (e.target === modal) closeModal();
    });

    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') closeModal();
    });

    // Leaving the tab or the page pauses the video at its current time.
    document.addEventListener('visibilitychange', function () {
        if (document.hidden) pauseAndRemember();
    });
    window.addEventListener('pagehide', pauseAndRemember);
})();
