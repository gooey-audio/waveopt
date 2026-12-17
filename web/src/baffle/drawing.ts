import { aperture, clearance, COLORS, type Design } from "./model";

export function frame(svg: SVGSVGElement, design: Design) {
  const w = svg.clientWidth, h = svg.clientHeight;
  const k = Math.min((w - 100) / design.width, (h - 82) / design.height);
  return { w, h, k, cx: w / 2 - 12, cy: h / 2 + 3 };
}

const definitions = `
  <linearGradient id="panel" x2=".2" y2="1">
    <stop stop-color="#4d545b"/><stop offset="1" stop-color="#2c3136"/>
  </linearGradient>
  <radialGradient id="cone">
    <stop stop-color="#0c0d0f"/><stop offset=".81" stop-color="#31373c"/>
    <stop offset=".84" stop-color="#090a0b"/><stop offset=".89" stop-color="#353a40"/>
    <stop offset=".96" stop-color="#111416"/><stop offset="1" stop-color="#262a2f"/>
  </radialGradient>
  <radialGradient id="cap" cx=".35" cy=".2" r=".8">
    <stop stop-color="#41464c"/><stop offset="1" stop-color="#111315"/>
  </radialGradient>
  <radialGradient id="horn">
    <stop stop-color="#060708"/><stop offset=".65" stop-color="#14171a"/><stop offset="1" stop-color="#676e75"/>
  </radialGradient>`;
export function drawPlan(svg: SVGSVGElement, design: Design, selected: number) {
  const { w, h, k, cx, cy } = frame(svg, design);
  if (k <= 0) return;
  const width = k * design.width, height = k * design.height;
  const l = cx - width / 2, r = cx + width / 2, t = cy - height / 2, b = cy + height / 2;
  const grid = [5, 10, 20, 50, 100, 200, 500].find(v => v * k >= 14)! * k;
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  let content = `<defs>${definitions}
    <pattern id="dots" x="${cx}" y="${cy}" width="${grid}" height="${grid}" patternUnits="userSpaceOnUse">
      <circle cx="1" cy="1" r=".92" fill="#a7bacf" opacity=".26"/>
    </pattern></defs>
    <rect width="100%" height="100%" fill="url(#dots)"/>
    <rect x="${l + 1}" y="${t + 5}" width="${width}" height="${height}" rx="4" fill="#090b0e"/>
    <rect x="${l}" y="${t}" width="${width}" height="${height}" rx="3" stroke="#828b94" fill="url(#panel)"/>
    <rect x="${l}" y="${t}" width="${width}" height="${height}" fill="url(#dots)"/>
    <path d="M${l-10} ${cy}H${r+10} M${cx} ${t-10}V${b+10}" stroke="#c9d4e2" opacity=".4" stroke-dasharray="6 5"/>
    <g fill="#b6c3d0" font-size="11" text-anchor="middle">
      <path d="M${l} ${t-12}v-12m0 6H${r}m0 -6v12 M${r+13} ${t}h12m-6 0V${b}m-6 0h12"
        stroke="#7a899a" fill="none"/>
      <text x="${cx}" y="${t-25}">${design.width} mm</text>
      <text transform="translate(${r+34} ${cy}) rotate(90)">${design.height} mm</text>
    </g>`;
  const pair = design.drivers;
  if (pair.length === 2 && pair[0].y === pair[1].y) {
    const x1 = cx + k * pair[0].x, x2 = cx + k * pair[1].x;
    content += `<path d="M${x1} ${b+10}v10m0 -5H${x2}m0 -5v10" stroke="#8e9daf" fill="none"/>
    <text x="${(x1+x2)/2}" y="${b+30}" text-anchor="middle" font-size="11" fill="#c5d2df">${+Math.abs(pair[0].x-pair[1].x).toFixed(2)} mm centres</text>`;
  }
  // Paint the selected piston last so its resize handle stays reachable.
  for (const i of [...pair.keys()].sort((a, b) => Number(a === selected) - Number(b === selected))) {
    const d = pair[i], a = aperture(d), rad = k * d.diameter / 2;
    const rx = rad * Math.cos((d.guide?.tilt ?? 0) * Math.PI / 180);
    const x = cx + k * d.x, y = cy - k * d.y;
    const active = i === selected, accent = COLORS[i];
    const invalid = clearance(design, a.x, a.y, i) <= a.radius + .5;
    const stroke = invalid ? "#ff785e" : accent;
    content += `<g transform="translate(${x} ${y})" data-driver="${i}" opacity="${d.mute ? .55 : 1}">
      <title>D${i+1} · Ø${d.diameter} mm · X ${d.x} · Y ${d.y}</title>`;
    if (d.guide) {
      content += `<circle cx="${k*d.guide.offset}" r="${a.radius*k}" fill="url(#horn)" stroke="${stroke}" stroke-width="1.4"/>`;
    }
    content += `<ellipse rx="${rx}" ry="${rad}" fill="url(#cone)" stroke="${stroke}" stroke-width="${active ? 2 : 1.2}"/>
      <ellipse rx="${rx*.35}" ry="${rad*.35}" fill="url(#cap)" stroke="#090a0c"/>
      <text y="4" font-size="11.5" text-anchor="middle" fill="${accent}" font-weight="650" style="paint-order:stroke;stroke:#101316;stroke-width:2">D${i+1}</text>`;
    if (active) content += `<ellipse rx="${rx+5}" ry="${rad+5}" fill="none" stroke="${stroke}" stroke-opacity=".75" stroke-dasharray="3 4"/>
      <g data-resize="1" transform="translate(${rx} 0)">
        <circle r="11" fill="transparent"/><circle r="5.5" fill="${stroke}" stroke="#f1f7ff" stroke-width="1.6"/>
      </g>`;
    content += "</g>";
  }
  svg.innerHTML = content;
}
