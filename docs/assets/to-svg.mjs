// Runs in the page once a board is laid out and writes it as one SVG: each box as a rect, each drawn mark as it is and
// each line of text as <text> at the place and width the browser gave it (textLength holds that width where another
// system's font is wider). No foreignObject: not every reader shows one. LABELS are the short words that may be a size
// smaller than the reading text.
export const LABELS = '.tag,.label,.zone,.where,.actor,.brow,.eyebrow,.caption';

export const TO_SVG = `(() => {
  const figure = document.querySelector('.figure'), at = figure.getBoundingClientRect();
  const W = Math.round(at.width), H = Math.ceil(at.height), ops = [], canvas = document.createElement('canvas').getContext('2d');
  const n = (v) => Math.round(v * 100) / 100;
  const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
  const seen = (colour) => colour && colour !== 'transparent' && !/^rgba\\(.*, 0\\)$/.test(colour);
  const put = (z, what) => ops.push([z, ops.length, what]);
  const boxOf = (r) => ({ x: r.left - at.left, y: r.top - at.top, w: r.width, h: r.height });

  // a drawn mark (icon, arrows, the sky) keeps its shapes; colours that came from the style sheet are written on it
  const drawing = (el, z) => {
    const b = boxOf(el.getBoundingClientRect()), copy = el.cloneNode(true);
    const from = el.querySelectorAll('*'), to = copy.querySelectorAll('*');
    from.forEach((e, i) => {
      const style = getComputedStyle(e);
      for (const name of ['fill', 'stroke']) {
        const said = (e.getAttribute(name) || '') + (e.getAttribute('style') || '');
        if (/currentColor|var\\(/.test(said) && (e.getAttribute(name) || e.style[name])) to[i].setAttribute(name, style[name]);
      }
      to[i].removeAttribute('style');
    });
    copy.setAttribute('x', n(b.x));
    copy.setAttribute('y', n(b.y));
    for (const [name, value] of [['width', b.w], ['height', b.h]]) copy.setAttribute(name, n(value));
    copy.setAttribute('overflow', 'visible');
    copy.removeAttribute('class');
    copy.removeAttribute('style');
    put(z, new XMLSerializer().serializeToString(copy));
  };

  const box = (el, style, z) => {
    let b = boxOf(el.getBoundingClientRect()), turn = '';
    if (el.classList.contains('shade')) {
      put(z, '<rect x="' + n(b.x) + '" y="' + n(b.y) + '" width="' + n(b.w) + '" height="' + n(b.h) + '" rx="13" fill="'
        + el.dataset.fill + '" filter="url(#shade)"/>');
      return;
    }
    const edge = parseFloat(style.borderTopWidth) || 0, filled = seen(style.backgroundColor), lined = edge > 0 && seen(style.borderTopColor);
    if (!filled && !lined) return;
    if (el.classList.contains('diamond')) {
      const w = el.offsetWidth, h = el.offsetHeight, cx = b.x + b.w / 2, cy = b.y + b.h / 2;
      b = { x: cx - w / 2, y: cy - h / 2, w, h };
      turn = ' transform="rotate(45 ' + n(cx) + ' ' + n(cy) + ')"';
    }
    const dash = style.borderTopStyle === 'dashed' ? ' stroke-dasharray="5 4"' : '';
    if (lined && b.h <= edge * 1.5) {
      put(z, '<path d="M' + n(b.x) + ' ' + n(b.y + edge / 2) + ' H' + n(b.x + b.w) + '" stroke="' + style.borderTopColor
        + '" stroke-width="' + edge + '"' + dash + '/>');
      return;
    }
    const half = lined ? edge / 2 : 0, round = style.borderTopLeftRadius;
    const r = Math.min(round.endsWith('%') ? b.w * parseFloat(round) / 100 : parseFloat(round) || 0, b.w / 2, b.h / 2);
    put(z, '<rect x="' + n(b.x + half) + '" y="' + n(b.y + half) + '" width="' + n(b.w - 2 * half) + '" height="' + n(b.h - 2 * half)
      + '" rx="' + n(Math.max(r - half, 0)) + '" fill="' + (filled ? style.backgroundColor : 'none') + '"'
      + (lined ? ' stroke="' + style.borderTopColor + '" stroke-width="' + edge + '"' + dash : '') + turn + '/>');
  };

  const words = (node, el, style, z) => {
    const range = document.createRange(), said = node.textContent, lines = [];
    for (let i = 0; i < said.length; i++) {
      range.setStart(node, i);
      range.setEnd(node, i + 1);
      const r = range.getClientRects()[0];
      // a space neither starts a line nor widens one: the next word's own place carries it
      if (!r || !r.width || /\\s/.test(said[i])) continue;
      const last = lines[lines.length - 1];
      if (last && Math.abs(last.top - r.top) < r.height / 2) {
        last.to = i + 1;
        last.left = Math.min(last.left, r.left);
        last.right = Math.max(last.right, r.right);
      } else lines.push({ from: i, to: i + 1, top: r.top, left: r.left, right: r.right, height: r.height });
    }
    const size = parseFloat(style.fontSize);
    canvas.font = style.fontWeight + ' ' + style.fontSize + ' ' + style.fontFamily;
    const rise = canvas.measureText('x').fontBoundingBoxAscent, fall = canvas.measureText('x').fontBoundingBoxDescent;
    const kind = el.closest('${LABELS}') ? ' class="label"' : '';
    const space = style.letterSpacing === 'normal' ? '' : ' letter-spacing="' + parseFloat(style.letterSpacing) + '"';
    const look = ' font-family="' + esc(style.fontFamily) + '" font-size="' + size + '" font-weight="' + style.fontWeight
      + '" fill="' + style.color + '"' + space + kind;
    const cased = (show) => (style.textTransform === 'uppercase' ? show.toUpperCase() : show);
    // a label turned upright is one line, read from its foot: it is written about its box's middle
    if (style.writingMode.startsWith('vertical')) {
      const b = boxOf(el.getBoundingClientRect()), cx = b.x + b.w / 2, cy = b.y + b.h / 2;
      put(z, '<text x="' + n(cx) + '" y="' + n(cy + (rise - fall) / 2) + '" text-anchor="middle" transform="rotate(-90 '
        + n(cx) + ' ' + n(cy) + ')"' + look + '>' + esc(cased(said.trim())) + '</text>');
      return;
    }
    for (const line of lines) {
      const show = cased(said.slice(line.from, line.to).replace(/\\s+/g, ' ').trim());
      if (!show) continue;
      // the content box of a line is rise + fall high: its baseline is rise under its top
      const y = line.top - at.top + (line.height - rise - fall) / 2 + rise;
      put(z, '<text x="' + n(line.left - at.left) + '" y="' + n(y) + '" textLength="' + n(line.right - line.left)
        + '" lengthAdjust="spacingAndGlyphs"' + look + '>' + esc(show) + '</text>');
    }
  };

  const walk = (el, z) => {
    const style = getComputedStyle(el);
    if (style.display === 'none') return;
    const own = el.matches('.grid,.board,.heading,.below') ? 0
      : style.position !== 'static' && style.zIndex !== 'auto' ? Number(style.zIndex) : z;
    if (el instanceof SVGElement) { drawing(el, el.classList.contains('ground') ? -1 : own); return; }
    if (el !== figure) box(el, style, own);
    el.childNodes.forEach((child) => {
      if (child.nodeType === 3 && child.textContent.trim()) words(child, el, style, own);
      else if (child.nodeType === 1) walk(child, own);
    });
  };
  walk(figure, 0);
  ops.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  return '<svg xmlns="http://www.w3.org/2000/svg" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '">'
    + '<rect width="' + W + '" height="' + H + '" fill="' + getComputedStyle(figure).backgroundColor + '"/>'
    + ops.map((op) => op[2]).join('\\n') + '</svg>';
})()`;
