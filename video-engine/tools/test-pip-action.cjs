const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");

const script = readFileSync(require("node:path").join(__dirname, "../src/pip_action.js"), "utf8");
const windowScope = {innerWidth: 1600, innerHeight: 900, getComputedStyle: x => ({display:x.display || "block",visibility:"visible"})};
const box = {width:640,height:480,top:0,bottom:480,left:0,right:640};
function video(options={}) {
    return {
        readyState:3, videoWidth:640, paused:false, display:"block",
        getBoundingClientRect:()=>box, requestPictureInPicture:async()=>true, ...options
    };
}
function evaluate(options={}, videos=[]) {
    return vm.runInNewContext(script, {...windowScope, document:{
        pictureInPictureEnabled:true, pictureInPictureElement:null, querySelectorAll:()=>videos, ...options
    }});
}
test("prefers playing ready video and skips hidden / disabled video", async () => {
    let opened = "";
    const choose = name => async () => { opened = name; };
    const candidates = [video({paused:true,requestPictureInPicture:choose("paused")}),
        video({display:"none",requestPictureInPicture:choose("hidden")}),
        video({disablePictureInPicture:true,requestPictureInPicture:choose("disabled")}),
        video({requestPictureInPicture:choose("playing")})];
    assert.equal(await evaluate({}, candidates),"opened");
    assert.equal(opened,"playing");
});
test("closes a native existing window before selecting another video", async () => {
    let closes = 0;
    assert.equal(await evaluate({pictureInPictureElement:{},exitPictureInPicture:async()=>{closes++;}}),"closed");
    assert.equal(closes,1);
});
test("returns fixed status for unavailable, blocked, and no ready video", async () => {
    assert.equal(await evaluate({pictureInPictureEnabled:false}),"unavailable");
    assert.equal(await evaluate({},[video({readyState:0})]),"no-video");
    assert.equal(await evaluate({},[video({requestPictureInPicture:async()=>{throw {name:"SecurityError"};}})]),"blocked");
});
