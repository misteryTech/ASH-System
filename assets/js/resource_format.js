/**
 * Safe rendering of resource text and media, shared by the Resources page and
 * the Manage Resources preview. Text is never parsed as HTML:
 *   blank line   -> new paragraph
 *   "- " lines   -> bullet list
 *   **bold**     -> bold
 *   http(s) URLs -> links (open in a new tab)
 */
(function () {
  "use strict";

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  /** Inline text: **bold** and links, as DOM nodes. */
  function inline(text) {
    const nodes = [];
    const pattern = /(\*\*[^*]+\*\*|https?:\/\/[^\s<>"']+)/g;
    let last = 0;
    let match;
    while ((match = pattern.exec(text))) {
      if (match.index > last) nodes.push(document.createTextNode(text.slice(last, match.index)));
      const token = match[0];
      if (token.startsWith("**")) {
        nodes.push(el("strong", "", token.slice(2, -2)));
      } else {
        const url = token.replace(/[.,;:!?)]+$/, "");
        const link = el("a", "", url);
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        nodes.push(link);
        if (url.length < token.length) nodes.push(document.createTextNode(token.slice(url.length)));
      }
      last = match.index + token.length;
    }
    if (last < text.length) nodes.push(document.createTextNode(text.slice(last)));
    return nodes;
  }

  function body(text) {
    const wrap = el("div", "resource-body");
    (text || "").replace(/\r\n/g, "\n").split(/\n\s*\n/).forEach((block) => {
      const lines = block.split("\n").filter((line) => line.trim());
      if (!lines.length) return;
      if (lines.every((line) => /^\s*[-*•]\s+/.test(line))) {
        const ul = el("ul");
        lines.forEach((line) => {
          const li = el("li");
          li.append(...inline(line.replace(/^\s*[-*•]\s+/, "")));
          ul.append(li);
        });
        wrap.append(ul);
      } else {
        const p = el("p");
        lines.forEach((line, index) => {
          if (index) p.append(el("br"));
          p.append(...inline(line));
        });
        wrap.append(p);
      }
    });
    return wrap;
  }

  /** The video (embedded YouTube / Vimeo, uploaded file, or a plain link), or null. */
  function video(item) {
    if (item.embed_url) {
      const ratio = el("div", "ratio ratio-16x9 resource-video");
      const frame = el("iframe");
      frame.src = item.embed_url; // built by the server for YouTube / Vimeo only
      frame.title = item.title;
      frame.loading = "lazy";
      frame.allow = "accelerometer; encrypted-media; gyroscope; picture-in-picture; fullscreen";
      frame.referrerPolicy = "strict-origin-when-cross-origin";
      frame.setAttribute("allowfullscreen", "");
      ratio.append(frame);
      return ratio;
    }
    if (item.video_file_url) {
      const player = el("video", "w-100 rounded resource-video");
      player.controls = true;
      player.preload = "metadata";
      player.src = item.video_file_url;
      return player;
    }
    if (item.video_url) {
      const link = el("a", "btn btn-outline-primary btn-sm", "Watch the video");
      link.href = item.video_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      return link;
    }
    return null;
  }

  function attachment(item) {
    if (!item.attachment_url) return null;
    const link = el("a", "btn btn-outline-secondary btn-sm");
    link.href = item.attachment_url;
    link.target = "_blank";
    link.rel = "noopener";
    const icon = el("i", "bi bi-paperclip me-1");
    icon.setAttribute("aria-hidden", "true");
    link.append(icon, item.attachment_name || "Attachment");
    return link;
  }

  window.ResourceFormat = { el, body, video, attachment };
})();
