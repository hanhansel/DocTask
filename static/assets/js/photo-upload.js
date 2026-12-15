/* Shrinks photos in the browser before they are uploaded, so they travel fast over Wi-Fi.
 *
 * The server shrinks every photo to the same 1600px again (apps/core/uploads.py), so the
 * stored quality does not depend on this step: it only makes the upload smaller.
 *
 * compressImage(file) resolves to a JPEG Blob, or rejects when this browser cannot read
 * the file (a PDF, or a format such as HEIC). Callers then decide what to do with it.
 */
(function (global) {
    var MAX_SIDE = 1600;
    var QUALITY = 0.82;
    var SERVER_PHOTO_EXTENSIONS = /\.(jpe?g|png|webp)$/i;

    function decodeWithImgTag(file) {
        return new Promise(function (resolve, reject) {
            var url = URL.createObjectURL(file);
            var img = new Image();
            img.onload = function () { URL.revokeObjectURL(url); resolve(img); };
            img.onerror = function () { URL.revokeObjectURL(url); reject(new Error('unreadable image')); };
            img.src = url;
        });
    }

    function decode(file) {
        // Decodes straight from the file, without first copying the whole photo into a
        // text string: much lighter on a phone's memory than the FileReader way.
        if (global.createImageBitmap) {
            return global.createImageBitmap(file, { imageOrientation: 'from-image' })
                .catch(function () { return decodeWithImgTag(file); });
        }
        return decodeWithImgTag(file);
    }

    global.compressImage = function (file) {
        return decode(file).then(function (image) {
            var scale = Math.min(1, MAX_SIDE / Math.max(image.width, image.height));
            var width = Math.max(1, Math.round(image.width * scale));
            var height = Math.max(1, Math.round(image.height * scale));
            var canvas = document.createElement('canvas');
            canvas.width = width;
            canvas.height = height;
            var context = canvas.getContext('2d');
            context.fillStyle = '#ffffff';  // a transparent PNG would otherwise turn black as JPEG
            context.fillRect(0, 0, width, height);
            context.drawImage(image, 0, 0, width, height);
            if (image.close) image.close();
            return new Promise(function (resolve, reject) {
                canvas.toBlob(function (blob) {
                    if (blob) resolve(blob); else reject(new Error('could not encode image'));
                }, 'image/jpeg', QUALITY);
            });
        });
    };

    /* True when the server accepts this file as a photo even without browser compression. */
    global.isServerPhoto = function (file) {
        return SERVER_PHOTO_EXTENSIONS.test((file && file.name) || '');
    };

    /* "IMG_0001.HEIC" -> "IMG_0001.jpg": the name a compressed photo is uploaded under. */
    global.jpegName = function (name, prefix) {
        return (prefix || '') + String(name || 'photo').replace(/\.[^/.]+$/, '') + '.jpg';
    };
})(window);
