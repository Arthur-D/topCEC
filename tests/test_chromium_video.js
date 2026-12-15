const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class FakeElement {
    constructor(localName = "", parent = null) {
        this.localName = localName;
        this.parent = parent;
        this.children = [];
        this.attributes = new Map();
        this.shadowRoot = null;
        this.isConnected = true;
        this.paused = true;
        this.ended = false;
        this.width = 2400;
        this.height = 1135;
        this.displayWidth = 1920;
        this.displayHeight = 908;
        this.displayed = true;
        this.visibility = "visible";
        this.opacity = 1;
    }

    append(child) {
        child.parent = this;
        this.children.push(child);
        return child;
    }

    attachShadow({mode}) {
        const root = new FakeShadowRoot(this);
        if (mode === "open") this.shadowRoot = root;
        return root;
    }

    querySelectorAll(selector) {
        const result = [];
        for (const child of this.children) {
            if (selector === "*" || child.localName === selector)
                result.push(child);
            result.push(...child.querySelectorAll(selector));
        }
        return result;
    }

    getBoundingClientRect() {
        return {width: this.displayWidth, height: this.displayHeight};
    }

    getRootNode() {
        return this.parent ? this.parent.getRootNode() : this;
    }

    checkVisibility(options) {
        assert.equal(options.checkVisibilityCSS, true);
        assert.equal(options.checkOpacity, true);
        return this.displayed && this.visibility === "visible" && this.opacity > 0;
    }

    setAttribute(name, value) {
        this.attributes.set(name, value);
    }

    getAttribute(name) {
        return this.attributes.get(name) ?? null;
    }

    removeAttribute(name) {
        this.attributes.delete(name);
    }
}

class FakeShadowRoot extends FakeElement {
    constructor(host) {
        super();
        this.host = host;
    }
}

class FakeDocument extends FakeElement {
    constructor() {
        super();
        this.documentElement = new FakeElement("html", this);
        this.listeners = new Map();
    }

    addEventListener(name, listener) {
        this.listeners.set(name, listener);
    }

    dispatchEvent(event) {
        this.listeners.get(event.type)?.(event);
    }
}

const document = new FakeDocument();
const messageListeners = [];
const chrome = {
    runtime: {
        onMessage: {
            addListener(listener) {
                messageListeners.push(listener);
            }
        }
    }
};
const context = {
    chrome,
    console,
    Date: {now: () => 0x123456789},
    Math: {random: () => 0.25},
    document,
    Event: class {
        constructor(type) {
            this.type = type;
        }
    },
    Element: FakeElement,
    WeakRef,
    Reflect
};
vm.createContext(context);

const root = path.resolve(__dirname, "..");
vm.runInContext(fs.readFileSync(
    path.join(root, "chromium-extension/video-main.js"), "utf8"), context);
vm.runInContext(fs.readFileSync(
    path.join(root, "chromium-extension/video.js"), "utf8"), context);

const host = document.append(new FakeElement("div", document));
const closed = host.attachShadow({mode: "closed"});
const video = closed.append(new FakeElement("video", closed));
video.paused = false;

function videoState() {
    let response;
    messageListeners[0]("topcec-video-state", null, value => {
        response = value;
    });
    return response.playing;
}

assert.equal(videoState(), true);
video.paused = true;
assert.equal(videoState(), false);
video.paused = false;
video.ended = true;
assert.equal(videoState(), false);
video.ended = false;
host.isConnected = false;
assert.equal(videoState(), false);

function reset() {
    document.children = [];
}

for (const mode of ["open", "closed"]) {
    reset();
    const outer = document.append(new FakeElement("div"));
    const shadow = outer.attachShadow({mode});
    const inner = shadow.append(new FakeElement("div"));
    const nested = inner.attachShadow({mode: "open"});
    const playing = nested.append(new FakeElement("video"));
    playing.paused = false;
    playing.muted = true;
    playing.displayWidth = 0;
    playing.displayHeight = 0;
    assert.equal(videoState(), true, `${mode}: nested muted HTML video`);
    playing.paused = true;
    assert.equal(videoState(), false, `${mode}: paused HTML video`);
    outer.isConnected = false;
}

reset();
const ordinaryVideo = document.append(new FakeElement("video"));
ordinaryVideo.paused = false;
assert.equal(videoState(), true, "ordinary HTML video");
ordinaryVideo.ended = true;
assert.equal(videoState(), false, "ended HTML video");

const canvasCases = [
    ["visible", {}, true],
    ["display none", {displayed: false}, false],
    ["visibility hidden", {visibility: "hidden"}, false],
    ["visibility collapse", {visibility: "collapse"}, false],
    ["transparent", {opacity: 0}, false],
    ["zero intrinsic width", {width: 0}, false],
    ["zero intrinsic height", {height: 0}, false],
    ["zero displayed width", {displayWidth: 0}, false],
    ["zero displayed height", {displayHeight: 0}, false]
];

for (const mode of ["open", "closed"]) {
    reset();
    const player = document.append(new FakeElement("video-player-container"));
    const shadow = player.attachShadow({mode});
    const canvas = shadow.append(new FakeElement("canvas"));
    for (const [label, properties, expected] of canvasCases) {
        Object.assign(canvas, new FakeElement("canvas"), properties);
        assert.equal(videoState(), expected, `${mode}: ${label} canvas`);
    }
    Object.assign(canvas, new FakeElement("canvas"));
    const wrapper = shadow.append(new FakeElement("div"));
    const nested = wrapper.attachShadow({mode});
    canvas.displayed = false;
    nested.append(new FakeElement("canvas"));
    assert.equal(videoState(), true, `${mode}: nested player canvas`);
    wrapper.isConnected = false;
    player.isConnected = false;
    reset();
    assert.equal(videoState(), false, `${mode}: disconnected player canvas`);
}

reset();
document.append(new FakeElement("canvas"));
assert.equal(videoState(), false, "unrelated document canvas");
const unrelated = document.append(new FakeElement("chart-widget"));
unrelated.attachShadow({mode: "open"}).append(new FakeElement("canvas"));
assert.equal(videoState(), false, "unrelated shadow canvas");
const unrelatedClosed = document.append(new FakeElement("chart-widget"));
unrelatedClosed.attachShadow({mode: "closed"}).append(new FakeElement("canvas"));
assert.equal(videoState(), false, "unrelated closed shadow canvas");
unrelatedClosed.isConnected = false;
const lightPlayer = document.append(new FakeElement("video-player-container"));
lightPlayer.append(new FakeElement("canvas"));
assert.equal(videoState(), false, "player light DOM canvas");

reset();
const zoom = document.append(new FakeElement("video-player-container"));
const zoomRoot = zoom.attachShadow({mode: "open"});
zoomRoot.append(new FakeElement("video"));
zoomRoot.append(new FakeElement("video"));
const hidden = zoomRoot.append(new FakeElement("canvas"));
Object.assign(hidden, {width: 1751, height: 985, displayWidth: 0,
    displayHeight: 0, displayed: false});
const empty = zoomRoot.append(new FakeElement("canvas"));
Object.assign(empty, {width: 0, height: 0, displayWidth: 0,
    displayHeight: 0, displayed: false});
assert.equal(videoState(), false, "Zoom hidden and empty canvases");
const visible = zoomRoot.append(new FakeElement("canvas"));
assert.equal(videoState(), true, "Zoom visible canvas alongside paused videos");
visible.displayed = false;
assert.equal(videoState(), false, "Zoom visible canvas becomes hidden");
