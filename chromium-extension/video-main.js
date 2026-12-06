// SPDX-License-Identifier: GPL-3.0-or-later
(function() {
    const closedRoots = [];
    const attachShadow = Element.prototype.attachShadow;

    Element.prototype.attachShadow = function(init) {
        const root = Reflect.apply(attachShadow, this, [init]);
        if (init?.mode === "closed") closedRoots.push(new WeakRef(root));
        return root;
    };

    function hasPlayingVideo(root) {
        for (const video of root.querySelectorAll("video")) {
            if (!video.paused && !video.ended) return true;
        }
        for (const element of root.querySelectorAll("*")) {
            if (element.shadowRoot && hasPlayingVideo(element.shadowRoot))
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
