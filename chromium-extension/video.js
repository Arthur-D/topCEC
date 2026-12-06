// SPDX-License-Identifier: GPL-3.0-or-later
function playingVideo(root) {
    for (const element of root.querySelectorAll("*")) {
        if (element.localName === "video" && !element.paused && !element.ended)
            return true;
        if (element.shadowRoot && playingVideo(element.shadowRoot))
            return true;
    }
    return false;
}

function playingVideoInMainWorld() {
    if (!document.documentElement) return null;
    const token = `${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}`;
    const attribute = `data-topcec-video-${token}`;
    document.documentElement.setAttribute("data-topcec-video-request", token);
    document.dispatchEvent(new Event("topcec-video-state-query"));
    const value = document.documentElement.getAttribute(attribute);
    document.documentElement.removeAttribute(attribute);
    document.documentElement.removeAttribute("data-topcec-video-request");
    if (value === "true") return true;
    if (value === "false") return false;
    return null;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (message === "topcec-video-state") {
        const mainWorld = playingVideoInMainWorld();
        sendResponse({
            playing: mainWorld === null ? playingVideo(document) : mainWorld
        });
    }
});
