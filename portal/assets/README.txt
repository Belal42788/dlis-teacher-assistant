portal/assets: the pictures of the school's public page (js/landing.js). Relative paths only, nothing is loaded from anywhere else.

logo.png   The school's logo, transparent. Used in the header (as it is) and in the footer (turned white by the page's CSS).
hero.jpg   The picture in the frame at the top of the page: the front of the school from the street, the curved glass corner, the DLIS
           sign on the wall, the entrance and its stairs. 4:3, 827 x 620 pixels, a real frame from the school's own video (the black bands
           the video letterboxes its frames with taken off, then a centred 4:3 crop of it). The frame in the page is 4:3 and fills without
           stretching, so a replacement photograph should be 4:3 too. Real photographs pass the school's own rules before they go in.
campus/    The pictures of the section at the bottom of the page ("the school in pictures"): the courtyard, the classrooms, the KG rooms,
           the pool and the corridors. All real frames from the school's video, black bands off, lightly denoised and sharpened, nothing
           else changed. 900 pixels wide each, shown in a grid in this order: 01, 02, 03, 04, 07-17. A file named after its number in the
           video keeps that number, so the two music room frames (05 and 06) are simply not here: the school does not want them on the site.
           To add or remove a picture, edit the pics list in js/landing.js (file, text key, width, height) and add its words to js/i18n.js.

The portal's own icons stay in portal/img/.
