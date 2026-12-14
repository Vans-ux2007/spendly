// main.js — students will add JavaScript here as features are built

// ------------------------------------------------------------------
// Landing page video modal
// ------------------------------------------------------------------
(function () {
    var modal = document.getElementById('video-modal');
    if (!modal) return;

    var video = document.getElementById('video-modal-player');
    var closeBtn = modal.querySelector('.video-modal-close');
    var openers = document.querySelectorAll('[data-video-open]');
    var STORE_KEY = 'spendlyVideoTime';
    var lastOpener = null;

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

    function playVideo() {
        video.currentTime = readSavedTime();
        var started = video.play();
        // If the browser blocks autoplay, the visible controls still work.
        if (started) started.catch(function () {});
    }

    // Stops the video and rewinds it (used when the modal is closed).
    function stopVideo() {
        video.pause();
        video.currentTime = 0;
    }

    // Pauses the video and remembers the timestamp (used when the page is left).
    function pauseAndRemember() {
        if (modal.hidden) return;
        video.pause();
        saveTime(video.currentTime);
    }

    function openModal(opener) {
        if (!modal.hidden) return;
        lastOpener = opener || null;

        modal.hidden = false;
        document.documentElement.classList.add('modal-open');
        closeBtn.focus();

        playVideo();
    }

    function closeModal() {
        if (modal.hidden) return;

        stopVideo();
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
