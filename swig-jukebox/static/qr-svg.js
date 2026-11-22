/* Disegna un QR code come SVG (usa qrcode.js di Kazuhiko Arase, licenza MIT). */
function qrSvg(testo, scuro, chiaro) {
  var qr = qrcode(0, "M");
  qr.addData(testo, "Byte");
  qr.make();
  var n = qr.getModuleCount(), margine = 2, lato = n + margine * 2, d = "";
  for (var r = 0; r < n; r++) {
    for (var c = 0; c < n; c++) {
      if (qr.isDark(r, c)) d += "M" + (c + margine) + " " + (r + margine) + "h1v1h-1z";
    }
  }
  var ns = "http://www.w3.org/2000/svg";
  var svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 " + lato + " " + lato);
  svg.setAttribute("shape-rendering", "crispEdges");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Codice QR per " + testo);
  var fondo = document.createElementNS(ns, "rect");
  fondo.setAttribute("width", lato); fondo.setAttribute("height", lato); fondo.setAttribute("fill", chiaro || "#fff");
  var moduli = document.createElementNS(ns, "path");
  moduli.setAttribute("d", d); moduli.setAttribute("fill", scuro || "#000");
  svg.appendChild(fondo); svg.appendChild(moduli);
  return svg;
}
