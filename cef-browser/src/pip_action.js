(async () => {
    if (document.pictureInPictureEnabled !== true) return "unavailable";
    try {
        if (document.pictureInPictureElement) {
            await document.exitPictureInPicture();
            return "closed";
        }
        const candidates = [...document.querySelectorAll("video")].filter(video => {
            if (video.disablePictureInPicture || video.readyState === 0 ||
                video.videoWidth === 0 || typeof video.requestPictureInPicture !== "function") {
                return false;
            }
            const style = getComputedStyle(video);
            const box = video.getBoundingClientRect();
            return style.display !== "none" && style.visibility === "visible" &&
                box.width > 0 && box.height > 0;
        });
        const score = video => {
            const box = video.getBoundingClientRect();
            const width = Math.max(0, Math.min(innerWidth, box.right) - Math.max(0, box.left));
            const height = Math.max(0, Math.min(innerHeight, box.bottom) - Math.max(0, box.top));
            return Math.min(width * height, 1e8);
        };
        candidates.sort((a, b) => (Number(a.paused) - Number(b.paused)) || score(b) - score(a));
        const video = candidates[0];
        if (!video) return "no-video";
        await video.requestPictureInPicture();
        return "opened";
    } catch (error) {
        if (error.name === "NotAllowedError" || error.name === "SecurityError") return "blocked";
        return "unavailable";
    }
})()
