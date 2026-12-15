// SPDX-License-Identifier: GPL-3.0-or-later
(function() {
    const closedRoots = [];
    const attachShadow = Element.prototype.attachShadow;

    Element.prototype.attachShadow = function(init) {
        const root = Reflect.apply(attachShadow, this, [init]);
        if (init?.mode === "closed") closedRoots.push(new WeakRef(root));
        return root;
    };

    function isVideoPlayerRoot(root) {
        for (let host = root.host; host; host = host.getRootNode().host) {
            if (host.localName === "video-player-container") return true;
        }
        return false;
    }

    function hasPlayingVideo(root, inVideoPlayer = isVideoPlayerRoot(root)) {
        inVideoPlayer ||= root.host?.localName === "video-player-container";
        for (const video of root.querySelectorAll("video")) {
            if (!video.paused && !video.ended) return true;
        }
        if (inVideoPlayer) {
            for (const canvas of root.querySelectorAll("canvas")) {
                if (canvas.width <= 0 || canvas.height <= 0) continue;
                const bounds = canvas.getBoundingClientRect();
                if (bounds.width > 0 && bounds.height > 0 &&
                    canvas.checkVisibility({
                        checkVisibilityCSS: true,
                        checkOpacity: true
                    })) return true;
            }
        }
        for (const element of root.querySelectorAll("*")) {
            if (element.shadowRoot &&
                hasPlayingVideo(element.shadowRoot, inVideoPlayer))
                return true;
        }
        return false;
    }

    document.addEventListener("topcec-video-state-query", () => {
        if (!document.documentElement) return;
        const token = document.documentElement.getAttribute(
            "data-topcec-video-request");
        if (!token || !/^[0-9a-f-]{1,80}$/.test(token)) return;
        const attribute = `data-topcec-video-${token}`;
        let playing = hasPlayingVideo(document);
        for (let index = closedRoots.length - 1; index >= 0; index--) {
            const root = closedRoots[index].deref();
            if (!root || !root.host.isConnected) {
                closedRoots.splice(index, 1);
            } else if (hasPlayingVideo(root)) {
                playing = true;
            }
        }
        document.documentElement.setAttribute(attribute, String(playing));
    });
})();
