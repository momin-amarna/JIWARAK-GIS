const $ = (name) => document.getElementById(name);
const map = L.map("map", {minZoom: 8, maxZoom: 18}).setView([31.93, 35.22], 11);
map.attributionControl.setPrefix(false).addAttribution("© OpenStreetMap contributors · لقطة محلية");
L.control.scale({metric: true, imperial: false, position: "bottomleft", maxWidth: 120}).addTo(map);
const kinds = {city: "مدينة", town: "بلدة", village: "قرية", hamlet: "تجمّع صغير", suburb: "ضاحية",
  road: "طريق", building: "مبنى", place: "معلم", landmark: "معلم"};
const layerNames = {boundary: "حد المحافظة الاستكشافي", landuse: "استعمال أرض مرسوم", buildings: "مبنى مرسوم",
  roads: "طريق مرسوم", labels: "مكان مسمّى", services: "خدمة مرسومة", abc: "تصنيف OSM استكشافي"};
const abcColors = {A: "#258268", B: "#a96d1a", C: "#645992"};
const roads = {motorway: ["طريق سريع", "#ad592a", 3.7], trunk: ["طريق رئيسي", "#ad592a", 3.2],
  primary: ["طريق رئيسي", "#b96731", 2.8], secondary: ["طريق ثانوي", "#6e7584", 2.1],
  tertiary: ["طريق فرعي", "#7b8692", 1.7], residential: ["طريق سكني", "#9ca5ad", 1.15],
  unclassified: ["طريق محلي", "#9ca5ad", 1.1], living_street: ["شارع سكني هادئ", "#9ca5ad", 1.1],
  service: ["طريق خدمة", "#a5a398", 1], footway: ["ممر مشاة", "#897e64", 1],
  path: ["مسار مرسوم", "#897e64", 1], track: ["مسلك", "#897e64", 1], pedestrian: ["شارع مشاة", "#897e64", 1]};
const land = {residential: "سكني", retail: "تجارة تجزئة", industrial: "صناعي", commercial: "تجاري",
  farmland: "أرض زراعية", orchard: "بستان", forest: "غابة", meadow: "مرج", grass: "غطاء عشبي"};
const built = new Set(["residential", "commercial", "industrial", "retail"]);
const serviceSymbols = new Map(Object.entries({
  restaurant: ["مطعم", "#EA580C", "M3 3v5q0 3 3 3t3-3V3M6 3v18M20 3q-6 3-6 11h6m0-11v18"],
  hospital: ["مستشفى", "#DC2626", "M6 21V3h12v18M6 9H2v12h20V9h-4M10 21v-5h4v5M12 6v6M9 9h6"],
  pharmacy: ["صيدلية", "#16A34A", "M4 12 12 4a5.66 5.66 0 0 1 8 8l-8 8a5.66 5.66 0 0 1-8-8ZM8 8l8 8"],
  school: ["مدرسة", "#2563EB", "M2 21h20M6 21V8l6-5 6 5v13M6 10l-4 2v9m16-11 4 2v9M10 21v-6h4v6M12 9v1"],
  university: ["جامعة", "#7C3AED", "M1 9l11-5 11 5-11 5zM5 11v6q7 5 14 0v-6M22 10v7"],
  cafe: ["مقهى", "#92400E", "M3 9h14v7q0 5-5 5H8q-5 0-5-5ZM17 10h2a3 3 0 0 1 0 6h-2M6 3v2m4-2v2m4-2v2"],
  bank: ["بنك", "#0891B2", "M2 8l10-5 10 5ZM5 11v6m5-6v6m4-6v6m5-6v6M2 21h20"],
  mosque: ["مسجد", "#0F766E", "M10 3A9 9 0 1 0 21 15 8 8 0 0 1 10 3ZM18 2v7m-3.5-3.5h7M16 3.5l4 4m0-4-4 4"],
  shopping: ["متجر", "#DB2777", "M4 7h16l1 14H3ZM8 10V6a4 4 0 0 1 8 0v4"],
  fuel: ["محطة وقود", "#64748B", "M2 21h13M4 21V3h9v18M4 10h9m0 3h2q2 0 2 2v2a2 2 0 0 0 4 0V8l-4-4m4 7h-3V6"],
  clinic: ["عيادة", "#BE123C", "M3 10l9-7 9 7v11H3ZM12 10v7m-3.5-3.5h7"],
  doctor: ["طبيب", "#B91C1C", "M5 3H3v5a5 5 0 0 0 10 0V3h-2M8 13v2a6 6 0 0 0 12 0v-3m0 0a2 2 0 1 1 0-4 2 2 0 1 1 0 4"],
  kindergarten: ["روضة أطفال", "#4F46E5", "M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18M9 9v1m6-1v1m-7 4q4 5 8 0"],
  college: ["كلية", "#6D28D9", "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14"],
  fast_food: ["وجبات سريعة", "#C2410C", "M3 10a9 7 0 0 1 18 0ZM2 14h20M3 18h18l-2 3H5Z"],
  atm: ["صرّاف آلي", "#0369A1", "M2 5h20v14H2ZM2 10h20M6 15h4"],
  transport: ["نقل ومواقف", "#475569", "M4 18V5Q4 2 12 2t8 3v13ZM4 11h16M7 15h1m8 0h1M6 18v3m12-3v3"],
  recreation: ["ترفيه", "#4D7C0F", "M12 2 5 11h3l-5 6h18l-5-6h3ZM12 17v5"],
  worship: ["دار عبادة", "#115E59", "M3 11l9-8 9 8M5 10v11h14V10M9 21v-6a3 3 0 0 1 6 0v6"],
  healthcare: ["منشأة صحية", "#9F1239", "M9 3h6v6h6v6h-6v6H9v-6H3V9h6Z"],
  education: ["تعليم", "#4338CA", "M5 3h14v18H5ZM5 16h14M9 8h6"],
  finance: ["خدمات مالية", "#155E75", "M2 5h20v14H2ZM12 15a3 3 0 1 1 0-6 3 3 0 0 1 0 6"],
  food: ["طعام وشراب", "#B45309", "M2 17h20M4 17a8 8 0 0 1 16 0M12 9V5M2 21h20"],
  service: ["خدمة أخرى", "#475569", "M12 3v18M3 12h18"],
}));
for (const [key, [label]] of serviceSymbols) kinds[key] = label;

function serviceKey(p) {
  const amenity = p.details?.amenity;
  const key = [p.service_subtype, amenity === "doctors" ? "doctor" : amenity, p.category, p.kind]
    .find(value => serviceSymbols.has(value));
  if (key === "worship" && /مسجد|جامع(?:\s|$)|\bmosque\b/i.test(p.name || "")) return "mosque";
  return key;
}

function symbol(kind) {
  const [label, color, shape] = serviceSymbols.get(kind) || serviceSymbols.get("service");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 32 32");
  svg.setAttribute("class", "service-icon");
  svg.setAttribute("aria-label", label);
  svg.setAttribute("role", "img");
  svg.dataset.symbol = kind;
  const tile = document.createElementNS(svg.namespaceURI, "rect");
  tile.setAttribute("width", "32");
  tile.setAttribute("height", "32");
  tile.setAttribute("rx", "9");
  tile.setAttribute("fill", color);
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("transform", "translate(4 4)");
  path.setAttribute("d", shape);
  svg.append(tile, path);
  return svg;
}
for (const [kind, [label]] of serviceSymbols) {
  const item = document.createElement("li");
  item.append(symbol(kind), label);
  $("service-key").append(item);
}
const fmt = new Intl.NumberFormat("ar-PS-u-nu-latn", {maximumFractionDigits: 2});
const conversationDate = new Intl.DateTimeFormat("ar-PS", {dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Hebron"});

function popup(feature, layer) {
  const p = feature.properties || {};
  const box = document.createElement("div");
  box.dir = "rtl";
  box.className = "feature-popup";
  const title = document.createElement("strong");
  title.textContent = p.name || kinds[serviceKey(p) || p.kind] || layerNames[p.map_layer] || "نتيجة على الخريطة";
  box.append(title);
  const values = [roads[p.highway]?.[0] || land[p.landuse] || kinds[p.place] || kinds[serviceKey(p) || p.kind] || layerNames[p.map_layer],
    Number.isFinite(p.distance_m) && fmt.format(p.distance_m) + " م بخط مستقيم",
    p.landuse && "استعمال مرسوم في OSM، والتصنيف القانوني غير متاح."];
  for (const value of values.filter(Boolean)) {
    const line = document.createElement("div");
    line.textContent = value;
    box.append(line);
  }
  if (p.source_id || p.building) {
    const details = document.createElement("details");
    const heading = document.createElement("summary");
    heading.textContent = "بيانات المصدر";
    details.append(heading, p.source_id ? `معرّف OSM: ${p.source_id}` : "",
      p.building ? ` · وسم المبنى: ${p.building}` : "");
    box.append(details);
  }
  layer.bindPopup(box);
}

function displayStyle({properties: p}) {
  if (p.abc_class) return {color: abcColors[p.abc_class], weight: 1.5, fillOpacity: .24};
  if (p.map_layer === "roads") {
    const [, color, weight] = roads[p.highway] || ["طريق مرسوم", "#9ca5ad", 1];
    return {color, weight, opacity: .92, dashArray: ["footway", "track", "path"].includes(p.highway) ? "3 4" : null};
  }
  if (p.map_layer === "buildings") return {color: "#926b60", weight: .65, fillColor: "#c59b8b", fillOpacity: .72};
  if (p.map_layer === "landuse") return {color: built.has(p.landuse) ? "#ac9674" : "#779677", weight: .7, fillOpacity: .25};
  return {color: "#4c7b68", weight: 1.5, dashArray: "5 4", fillOpacity: .025};
}

function displayPoint(feature, pos, pane) {
  const p = feature.properties;
  const label = p.map_layer === "labels";
  const kind = serviceKey(p) || "service";
  const content = label ? document.createElement("span") : symbol(kind);
  if (label) content.textContent = p.name;
  const icon = L.divIcon({html: content, className: label ? `place-label ${p.label_kind}` : "poi",
    iconSize: label ? [0, 0] : [22, 22], iconAnchor: label ? [0, 0] : [11, 11]});
  return L.marker(pos, {icon, pane, title: p.name || kinds[serviceKey(p) || p.kind] || "خدمة مرسومة"});
}

const controls = [...document.querySelectorAll("#map-layers input")];
const displayLayers = {};
for (const [index, key] of ["boundary", "abc", "landuse", "buildings", "roads", "labels", "services"].entries()) {
  const pane = map.createPane(key);
  pane.style.zIndex = 402 + index * 5;
  pane.classList.add("base-pane");
  displayLayers[key] = L.geoJSON(null, {pane: key, style: displayStyle, bubblingMouseEvents: false,
    pointToLayer: (feature, pos) => displayPoint(feature, pos, key), onEachFeature: popup}).addTo(map);
}
function visibleLabels(features) {
  const boxes = [];
  const size = map.getSize();
  return features.filter(({geometry, properties}) => {
    const [lon, lat] = geometry.coordinates;
    const {x, y} = map.latLngToContainerPoint([lat, lon]);
    const half = Math.min(82, 5 + properties.name.length * 3.5);
    if (x < half || x > size.x - half || y < 12 || y > size.y - 13 ||
        boxes.some((box) => Math.abs(box.y - y) < 20 && Math.abs(box.x - x) < box.half + half)) return false;
    boxes.push({x, y, half});
    return true;
  });
}
map.createPane("analysis").style.zIndex = 450;
const overlays = L.geoJSON(null, {
  pane: "analysis", bubblingMouseEvents: false,
  style: (feature) => feature.properties.abc_class
    ? {...displayStyle(feature), weight: 3, fillOpacity: .42}
    : {color: "#14896b", weight: 3, fillOpacity: .15},
  pointToLayer: (feature, pos) => {
    const p = feature.properties;
    const kind = serviceKey(p);
    if (p.batch_target && !kind) return L.circleMarker(pos, {pane: "analysis", radius: 5,
      color: "#65458b", weight: 2, fillOpacity: .7, bubblingMouseEvents: false});
    if (kind) {
      const icon = L.divIcon({html: symbol(kind), className: "poi result-symbol",
        iconSize: [26, 26], iconAnchor: [13, 13]});
      return L.marker(pos, {icon, pane: "analysis", title: p.name || kinds[serviceKey(p) || p.kind]});
    }
    return L.circleMarker(pos, {pane: "analysis", radius: 7, color: "#174f41", weight: 2,
      fillColor: "#ffd07e", fillOpacity: 1, bubblingMouseEvents: false});
  },
  onEachFeature: (feature, layer) => {
    const id = feature.properties.id;
    if (id && (feature.properties.batch_source || Number.isFinite(feature.properties.distance_m))) {
      resultMarkers.set(id, layer);
      layer.on("click", () => selectResult(id, {fromMap: true}));
    } else popup(feature, layer);
  },
}).addTo(map);
map.createPane("distances").style.zIndex = 445;
const batchLines = L.geoJSON(null, {pane: "distances", interactive: false,
  style: {color: "#123B46", opacity: 0.8, weight: 3}}).addTo(map);
const distanceLines = L.geoJSON(null, {pane: "distances", interactive: false,
  style: {color: "#9b4a22", weight: 3, dashArray: "6 5"}}).addTo(map);
map.createPane("selection").style.zIndex = 460;
const drawing = L.layerGroup().addTo(map);
const selectionStyle = {pane: "selection", interactive: false, color: "#3761a1"};
let session, selection, mode, pending = false;
let vertices = [], selectionRevision = 0, selectionTouched = false;
let shownTurn, activeFeature, restoring = false, viewTimer, viewWrites = Promise.resolve();
let turns = new Map(), lastPaged, pageCursor, referenceName;
const resultMarkers = new Map();
let viewportTimer, viewportRequest, requestedViewport, displayedViewport, viewportEpoch = 0;
const mapStatus = $("map-status");

const preferences = new Map();
function preference(key, value, storage = "localStorage") {
  if (value === undefined && preferences.has(key)) return preferences.get(key);
  if (value !== undefined) preferences.set(key, value);
  try {
    if (value === undefined) return window[storage].getItem(key);
    if (value === null) window[storage].removeItem(key);
    else window[storage].setItem(key, value);
  } catch {
    return preferences.get(key) ?? null;
  }
}

async function request(url, options) {
  let response, payload;
  try {
    response = await fetch(url, options);
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("تعذّر الاتصال بالخدمة المحلية. تحقّق من تشغيل التطبيق.");
  }
  try {
    payload = await response.json();
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("تعذّرت قراءة رد الخدمة المحلية. أعد المحاولة.");
  }
  if (!response.ok) throw new Error(typeof payload?.detail === "string" ? payload.detail
    : response.status === 422 ? "المدخلات غير صالحة. تحقق من السؤال أو التحديد على الخريطة." : "تعذّر الاتصال بالخدمة المحلية.");
  return payload;
}

function refreshMap() {
  const b = map.getBounds();
  const bbox = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((n) => n.toFixed(6)).join(",");
  const visible = controls.filter((input) => input.checked).map((input) => input.value);
  const query = new URLSearchParams({bbox, zoom: map.getZoom(), layers: visible.join(",")}).toString();
  if (query === requestedViewport) return;
  requestedViewport = query;
  const epoch = ++viewportEpoch;
  clearTimeout(viewportTimer);
  viewportRequest?.abort();
  if (query === displayedViewport) return;
  viewportTimer = setTimeout(async () => {
    const controller = new AbortController();
    viewportRequest = controller;
    try {
      const result = await request("/api/map/features?" + query, {signal: controller.signal});
      if (controller.signal.aborted || epoch !== viewportEpoch) return;
      if (result.available === false) throw new Error("map unavailable");
      // Keep the current map visible until a complete, current response is ready.
      for (const [key, group] of Object.entries(displayLayers)) {
        const matches = result.features.filter((item) => item.properties.map_layer === key);
        const rows = key === "labels" ? visibleLabels(matches) : matches;
        const signature = JSON.stringify(rows);
        if (group.displaySignature !== signature) {
          group.clearLayers().addData(rows);
          group.displaySignature = signature;
        }
      }
      const snapshot = result.sources?.[0];
      if (snapshot) $("map-source").textContent = result.abc_status === "available" ? result.abc_source.coverage
        : [snapshot.title, snapshot.snapshot_date, result.coverage].filter(Boolean).join(" · ");
      displayedViewport = query;
      $("map-detail").textContent = result.abc_status === "unavailable" ? "تعذّر التحقق من طبقة أ/ب/ج."
          : result.truncated ? "عرض محدود · قرّب الخريطة لتفاصيل أكثر"
          : map.getZoom() < 16 && visible.includes("buildings") ? "المباني عند تكبير ١٦" : "";
    } catch (error) {
      if (error.name !== "AbortError" && epoch === viewportEpoch) {
        requestedViewport = undefined;
        $("map-detail").textContent = "تعذّر تحديث الخريطة. حرّكها أو جرّب التكبير لإعادة المحاولة.";
      }
    }
  }, 220);
}
map.on("moveend", () => { refreshMap(); queueView(); });
for (const input of controls) input.addEventListener("change", () => {
  const layer = displayLayers[input.value];
  if (input.checked) layer.addTo(map);
  else layer.remove();
  refreshMap();
  queueView();
});
refreshMap();

function showSelection() {
  drawing.clearLayers();
  if ((mode === "polygon" || selection?.kind === "polygon") && vertices.length) {
    const latlngs = vertices.map(([x, y]) => [y, x]);
    const shape = selection ? L.polygon : L.polyline;
    shape(latlngs, {...selectionStyle, dashArray: "5 4"}).addTo(drawing);
    if (!selection) latlngs.forEach((p, index) => L.circleMarker(p, {...selectionStyle, radius: index ? 3 : 7}).addTo(drawing));
    mapStatus.textContent = selection ? "تم تحديد المضلع. اكتب سؤالك." : "بعد ثلاث نقاط، اضغط النقطة الأولى أو زر إغلاق المضلع.";
  } else if (selection?.center) {
    const [lon, lat] = selection.center;
    const at = [lat, lon];
    L.circleMarker(at, {...selectionStyle, radius: 6}).addTo(drawing);
    if (selection.kind === "radius")
      L.circle(at, {...selectionStyle, radius: selection.radius_m, dashArray: "5 4"}).addTo(drawing);
    mapStatus.textContent = selection.kind === "radius"
      ? "تم تحديد دائرة بنصف قطر " + selection.radius_m + " م." : referenceName ? "الموقع المرجعي: " + referenceName : "تم تحديد نقطة.";
  }
}

function changeSelection() {
  referenceName = undefined;
  selectionRevision++;
  selectionTouched = true;
  clearResults();
  updatePages();
  queueView();
}

function finishPolygon() {
  if (mode !== "polygon" || new Set(vertices.map(String)).size < 3) {
    mapStatus.textContent = "المضلع يحتاج إلى ثلاث نقاط مختلفة على الأقل.";
    return;
  }
  changeSelection();
  selection = {kind: "polygon", ring: [...vertices, vertices[0]]};
  mode = undefined;
  $("finish").hidden = true;
  $("map").classList.remove("selecting");
  showSelection();
}

for (const button of document.querySelectorAll("[data-mode]")) {
  button.addEventListener("click", () => {
    mode = button.dataset.mode;
    changeSelection();
    map.closePopup();
    $("map").classList.add("selecting");
    selection = undefined;
    vertices = [];
    drawing.clearLayers();
    document.querySelectorAll("[data-mode]").forEach((item) => item.setAttribute("aria-pressed", item === button));
    $("finish").hidden = $("undo").hidden = mode !== "polygon";
    $("radius-field").hidden = mode !== "radius";
    mapStatus.textContent = {point: "انقر على الخريطة لتحديد نقطة.", radius: "اختر مركز الدائرة.",
      polygon: "انقر لإضافة رؤوس المضلع."}[mode];
  });
}

function readRadius() {
  const input = $("radius");
  const value = input.valueAsNumber;
  if (Number.isInteger(value) && value >= 1 && value <= 3000) return value;
  if (selection?.kind === "radius") input.value = selection.radius_m;
  mapStatus.textContent = "اختر عددًا صحيحًا بين 1 و3000 متر. لم يتغيّر التحديد.";
  return null;
}

map.on("click", (e) => {
  if (!mode) return;
  const point = [e.latlng.lng, e.latlng.lat];
  if (mode === "polygon") {
    if (vertices.length >= 3) {
      const first = map.latLngToContainerPoint([vertices[0][1], vertices[0][0]]);
      if (first.distanceTo(e.containerPoint) <= 12) return finishPolygon();
    }
    if (vertices.length >= 1999) return;
    if (vertices.some((vertex) => vertex[0] === point[0] && vertex[1] === point[1])) return;
    selection = undefined;
    vertices.push(point);
  } else {
    const radius = mode === "radius" ? readRadius() : null;
    if (mode === "radius" && radius === null) return;
    selection = mode === "point" ? {kind: "point", center: point} : {kind: "radius", center: point, radius_m: radius};
    mode = undefined;
    $("map").classList.remove("selecting");
  }
  changeSelection();
  showSelection();
});
function syncRadius() {
  const value = readRadius();
  if (value === null) return false;
  if (selection?.kind === "radius" && selection.radius_m !== value) {
    selection.radius_m = value;
    changeSelection();
    showSelection();
  }
  return true;
}
$("radius").addEventListener("change", syncRadius);
$("finish").addEventListener("click", finishPolygon);
$("undo").addEventListener("click", () => {
  if (mode === "polygon" || selection?.kind === "polygon") {
    changeSelection();
    mode = "polygon";
    $("finish").hidden = false;
    $("map").classList.add("selecting");
    vertices.pop();
    selection = undefined;
    showSelection();
  }
});
$("clear").addEventListener("click", () => {
  changeSelection();
  vertices = [];
  selection = mode = undefined;
  $("map").classList.remove("selecting");
  $("finish").hidden = $("undo").hidden = $("radius-field").hidden = true;
  document.querySelectorAll("[data-mode]").forEach((item) => item.setAttribute("aria-pressed", false));
  drawing.clearLayers();
  mapStatus.textContent = "مُسح التحديد.";
});

function message(text, className) {
  const entry = document.createElement("article");
  entry.className = className;
  const content = document.createElement("p");
  content.textContent = text;
  if (text) entry.append(content);
  $("chat").append(entry);
  $("chat").scrollTop = $("chat").scrollHeight;
  return entry;
}

const statuses = {ok: "نتيجة", partial: "نتيجة جزئية", empty: "لا توجد مطابقة", error: "تعذّر إكمال الطلب",
  resource_unavailable: "الموارد غير كافية حاليًا", invalid_plan: "الطلب يحتاج صياغة أوضح",
  invalid_input: "مدخلات غير صالحة", unsupported: "غير مدعوم", needs_clarification: "يلزم توضيح"};
const metricNames = {area: "مساحة النطاق", mapped_records: "السجلات المطابقة", clipped_road_length: "طول الطرق داخل النطاق",
  straight_line_distance: "المسافة المستقيمة", first_area: "سجلات النطاق الأول", second_area: "سجلات النطاق الثاني"};
const seriesLabels = {census: "تعداد", projection: "إسقاط سكاني"};
const toolLabels = {place_search: "بحث عن اسم", place_resolve: "تحديد معلم", nearest: "أقرب معالم", make_buffer: "إنشاء نطاق",
  measure: "قياس", feature_search: "بحث في النطاق", statistics_lookup: "استرجاع إحصاء", statistics_compare: "مقارنة إحصائية",
  spatial_compare: "مقارنة مكانية", straight_distance: "مسافة مستقيمة", document_search: "بحث في الوثائق",
  catalog_list: "استعراض المصادر", classify_abc: "التصنيف الاستكشافي أ/ب/ج", batch_nearest: "ربط أقرب هدف لكل معلم"};

function table(title, headings, rows) {
  const scroller = document.createElement("div");
  scroller.className = "table-scroll";
  const grid = document.createElement("table");
  grid.createCaption().textContent = title;
  const header = grid.createTHead().insertRow();
  for (const label of headings) {
    const cell = document.createElement("th");
    cell.scope = "col";
    cell.textContent = label;
    header.append(cell);
  }
  const body = grid.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    for (const value of row) line.insertCell().textContent = value;
  }
  scroller.append(grid);
  return scroller;
}

const detailNames = {school: "نوع المدرسة", "school:type": "التصنيف المدرسي", "isced:level": "المستوى التعليمي",
  grades: "الصفوف", gender: "الفئة", operator: "الجهة المشغلة", "operator:type": "نوع الجهة المشغلة",
  "healthcare:speciality": "التخصص", speciality: "التخصص", emergency: "الطوارئ", wheelchair: "إتاحة الكرسي المتحرك",
  shop: "نوع المتجر", brand: "العلامة التجارية", opening_hours: "ساعات العمل", cuisine: "نوع المطبخ",
  public_transport: "النقل العام", amenity: "نوع المرفق", leisure: "نوع النشاط", landuse: "استعمال مرسوم"};

function action(label, handler, className) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  if (className) button.className = className;
  button.addEventListener("click", handler);
  return button;
}

function resultList(result, turnId) {
  const list = document.createElement("ol");
  list.className = "result-list";
  for (const {properties: p} of result.features.filter(({properties}) => Number.isFinite(properties.distance_m))) {
    const row = document.createElement("li");
    const label = p.name || kinds[serviceKey(p) || p.kind] || "مرفق بلا اسم في المصدر";
    const button = action(label, () => {
      if (showTurn(turnId, false)) selectResult(p.id);
    }, "result-row");
    const kind = serviceKey(p);
    if (kind) button.prepend(symbol(kind));
    button.dataset.feature = p.id;
    button.setAttribute("aria-pressed", "false");
    const distance = document.createElement("strong");
    distance.textContent = `${fmt.format(p.distance_m)} م`;
    button.append(distance);
    const details = document.createElement("details");
    const heading = document.createElement("summary");
    heading.textContent = "تفاصيل المرفق";
    const data = Object.entries(p.details || {});
    details.append(heading, table("بيانات المصدر", ["الحقل", "القيمة"], [
      ["الفئة", kinds[serviceKey(p) || p.kind] || "معلم مرسوم"], ["ساعات العمل", p.details?.opening_hours || "غير متاح في المصدر"],
      ...(p.establishment ? [["سجلات OSM المرتبطة", p.establishment.members
        .map((member) => member.osm_type + " " + member.osm_id).join(" · ")]] : []),
      ...data.filter(([key]) => key !== "opening_hours").map(([key, value]) => [detailNames[key] || key, value]),
    ]));
    row.append(button, details);
    list.append(row);
  }
  return list;
}

function batchLabel(name, id, kind) {
  if (name?.trim() && name !== id && !/^(points|lines|multipolygons):\d+$/.test(name)) return name;
  if (!id) return "—";
  const label = kinds[kind] || "معلم";
  return label + (["school", "healthcare", "clinic", "pharmacy", "university", "landuse"].includes(kind)
    ? " غير مسماة" : " غير مسمى");
}

function batchRows(batch, turnId) {
  const labels = {matched: "مطابق", unmatched_within_limit: "بلا هدف ضمن الحد", partial_coverage: "تغطية غير مكتملة"};
  const grid = table("الأزواج", ["المصدر", "الهدف", "المسافة / الحالة"], []);
  const body = grid.querySelector("tbody");
  for (const pair of batch.rows) {
    const line = body.insertRow();
    const button = action(batchLabel(pair.source_name, pair.source_id, batch.source_set?.selector), () => {
      if (showTurn(turnId, false)) selectResult(pair.source_id);
    }, "result-row");
    button.dataset.feature = pair.source_id;
    button.setAttribute("aria-pressed", "false");
    const source = serviceKey({kind: batch.source_set?.selector, name: pair.source_name});
    if (source) button.prepend(symbol(source));
    line.insertCell().append(button);
    const cell = line.insertCell();
    const target = serviceKey({kind: batch.target_set?.selector, name: pair.target_name});
    if (target && pair.target_id) cell.append(symbol(target));
    cell.append(batchLabel(pair.target_name, pair.target_id, batch.target_set?.selector));
    line.insertCell().textContent = pair.distance_m == null ? labels[pair.row_status] : fmt.format(pair.distance_m) + " م";
  }
  return grid;
}

function batchRefine() {
  const form = document.createElement("form");
  form.className = "batch-refine";
  const operator = document.createElement("select");
  operator.setAttribute("aria-label", "شرط المسافة");
  for (const [key, label] of Object.entries({gt: "أكبر من", gte: "على الأقل", lt: "أقل من", lte: "على الأكثر", eq: "يساوي"}))
    operator.add(new Option(label, key));
  const value = document.createElement("input");
  Object.assign(value, {type: "number", min: 0, max: 3000, step: "any", required: true, placeholder: "متر"});
  value.setAttribute("aria-label", "عتبة المسافة بالمتر");
  const submit = document.createElement("button");
  submit.type = "submit";
  submit.textContent = "تصفية جميع الأزواج";
  form.append(operator, value, submit);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    send("تصفية الأزواج: " + operator.selectedOptions[0].text + " " + value.value + " م",
      undefined, {action: "batch_filter", batch_filter: {operator: operator.value, distance_m: value.valueAsNumber}});
  });
  return form;
}

function answer(result, turnId, revision, nextPage = false) {
  const answerText = result.summary_ar ?? result.answer_ar ?? "";
  const entry = message(answerText.replace("أعدها عقارك", "أعدها فريق جِوارك GIS"), "assistant");
  if (result.status === "resource_unavailable" || result.status === "error") {
    const hint = document.createElement("p");
    hint.textContent = result.status === "resource_unavailable"
      ? "إذا كانت الذاكرة منخفضة، أغلق التطبيقات غير الضرورية ثم أعد المحاولة. يمكنك استخدام أزرار الخريطة دون تحميل النموذج."
      : "تحقق من جاهزية الخدمات المحلية ثم أعد المحاولة. تعذّر التنفيذ لا يعني غياب النتائج.";
    entry.append(hint);
  }
  entry.dataset.turn = turnId;
  const previous = turns.get(lastPaged);
  const root = result.page && nextPage && previous?.result.page.query_key === result.page.query_key ? previous.root : turnId;
  turns.set(turnId, {result, revision, root, entry});
  if (result.page) lastPaged = turnId;
  entry.dataset.status = result.status;
  const status = document.createElement("h3");
  status.textContent = statuses[result.status] || "نتيجة";
  if (result.batch?.analysis_complete === false) {
    const warning = document.createElement("strong");
    warning.setAttribute("role", "alert");
    warning.textContent = "التغطية غير مكتملة لبعض المصادر. لا يعني غياب المطابقات عدم وجود منشآت.";
    entry.prepend(warning);
  }
  entry.prepend(status);
  if (result.summary_ar !== undefined) {
    const metrics = result.summary_ar && result.metrics.length === 1 && result.metrics[0].key === "mapped_records"
      ? [] : result.metrics;
    if (metrics.length) entry.append(table("القياسات", ["المقياس", "القيمة", "الوحدة"],
      metrics.map((p) => [metricNames[p.key], fmt.format(p.value), p.unit])));
    if (result.observations.length) entry.append(table("قيم منشورة", ["الجغرافيا", "السنة والسلسلة", "القيمة"],
      result.observations.map((p) => [p.label, `${p.year} · ${seriesLabels[p.series]}`, `${fmt.format(p.value)} ${p.unit}`])));
    const distances = resultList(result, turnId);
    if (result.batch) entry.append(batchRows(result.batch, turnId));
    else if (distances.childElementCount) entry.append(distances);
    else if (result.scope?.area && result.features.length) {
      const names = [...new Set(result.features.map(({properties}) => properties.name).filter(Boolean))];
      if (names.length) {
        const details = document.createElement("details");
        const heading = document.createElement("summary");
        heading.textContent = "أسماء من المعالم الظاهرة";
        details.append(heading, table("الأسماء المسجلة", ["المعلم"], names.slice(0, 12).map((name) => [name])));
        entry.append(details);
      }
    }
    for (const text of result.limitations) {
      const line = document.createElement("p");
      line.className = "limitation";
      line.textContent = text;
      entry.append(line);
    }
  }
  if (result.citations?.length) {
    const heading = document.createElement("h4");
    heading.textContent = "المصادر";
    const list = document.createElement("ul");
    for (const citation of result.citations) {
      const item = document.createElement("li");
      const label = [citation.title, citation.publisher, citation.version,
        citation.page ? "صفحة PDF " + citation.page : null].filter(Boolean).join(" · ");
      let url;
      try { url = new URL(citation.url); } catch { url = undefined; }
      if (url?.protocol === "https:") {
        const link = document.createElement("a");
        link.href = url.href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = label;
        item.append(link);
      } else item.textContent = label;
      list.append(item);
    }
    entry.append(heading, list);
  }
  if (result.trace?.length) {
    const trace = document.createElement("details");
    trace.className = "technical";
    const title = document.createElement("summary");
    title.textContent = "تفاصيل التحليل والمصادر";
    trace.append(title);
    const engine = document.createElement("p");
    engine.textContent = result.execution === "model" && result.model
      ? "النموذج المحلي: " + result.model : "تنفيذ محلي عبر أدوات MCP";
    trace.append(engine);
    for (const step of result.trace) {
      const paragraph = document.createElement("p");
      paragraph.textContent = "MCP · " + step.tool + " · " + (toolLabels[step.tool] || step.tool) + " · " + (statuses[step.status] || step.status) +
        " · " + step.elapsed_ms + " مللي ثانية" +
        (step.method ? " · " + step.method : "");
      trace.append(paragraph);
    }
    if (result.trace.some(step => !["document_search", "catalog_list"].includes(step.tool))) {
      const sql = document.createElement("p");
      sql.textContent = "استعلامات PostGIS للقراءة فقط. تظهر الأداة وطريقة القياس أعلاه.";
      trace.append(sql);
    }
    entry.append(trace);
  }
  for (const candidate of result.candidates || []) {
    const button = document.createElement("button");
    button.type = "button";
    const matched = candidate.name_match?.value;
    button.className = "place-choice";
    const types = {neighbourhood: "حي", quarter: "حي", locality: "منطقة", isolated_dwelling: "تجمّع سكني"};
    button.textContent = candidate.name + " · " + (types[candidate.kind] || kinds[candidate.kind] || "معلم") +
      (matched && matched !== candidate.name ? " · اسم مطابق: " + matched : "");
    const context = document.createElement("small");
    const areas = [...new Set([candidate.district, candidate.locality, ...(candidate.admin_areas || [])].filter(Boolean))];
    const geometry = {node: "نقطة", way: "مسار أو مساحة", relation: "علاقة مكانية"};
    context.textContent = [geometry[candidate.source_type], ...areas].filter(Boolean).join(" · ");
    if (candidate.center?.length === 2) {
      const coordinates = document.createElement("bdi");
      coordinates.dir = "ltr";
      coordinates.textContent = candidate.center.slice().reverse().map(n => n.toFixed(5)).join(", ");
      context.append(" · ", coordinates);
    }
    button.append(context);
    button.addEventListener("click", () => send("اختيار " + candidate.name, candidate.id));
    entry.append(button);
  }
  if (result.page) {
    const paging = document.createElement("nav");
    paging.className = "pagination";
    paging.setAttribute("aria-label", "صفحات النتائج");
    entry.insertBefore(paging, entry.querySelector(".result-list"));
  } else if (result.batch) {
    const pager = document.createElement("nav");
    pager.className = "pagination batch-pages";
    pager.setAttribute("aria-label", "صفحات الأزواج");
    entry.append(pager);
  } else if (hasMap(result) && !entry.querySelector(".result-row")) {
    entry.append(action("عرض على الخريطة", () => showTurn(turnId, true), "show-on-map"));
  }
  return entry;
}

function hasMap(result) {
  return Boolean(result.features?.length || result.geometries?.length || result.page || result.batch ||
    (result.status === "empty" && result.trace?.length));
}

function updatePages() {
  const queries = Map.groupBy([...turns].filter(([, item]) => item.result.page), ([, item]) => item.root);
  for (const [id, {result, entry, revision}] of turns) {
    if (!result.page) continue;
    const pages = queries.get(turns.get(id).root);
    const index = pages.findIndex(([pageId]) => pageId === id);
    const offset = pages.slice(0, index).reduce((n, [, page]) => n + page.result.features.length, 0);
    const count = result.features.length;
    const current = revision === null || revision === selectionRevision;
    const info = document.createElement("span");
    info.textContent = `${count ? offset + 1 + "–" + (offset + count) : 0} من ${result.page.total_results ?? result.page.total_matching_records} · المسافة بخط مستقيم`;
    const paging = entry.querySelector(".pagination");
    paging.replaceChildren(info);
    if (index && current) paging.append(action("السابق", () => openPage(pages[index - 1][0])));
    const cursor = result.page.next_cursor;
    const canFetch = lastPaged === id && pageCursor && cursor &&
      pageCursor.query_key === cursor.query_key && pageCursor.feature_id === cursor.feature_id;
    if (cursor && current && (pages[index + 1] || canFetch)) paging.append(action("التالي", () => {
      if (pages[index + 1]) return openPage(pages[index + 1][0]);
      send("الصفحة التالية", undefined, {action: "next_page", query_key: cursor.query_key, cursor_id: cursor.feature_id});
    }));
  }
  updateBatchPages();
}

function updateBatchPages() {
  const batches = [...turns].filter(([, row]) => row.result.batch);
  const newest = batches.at(-1);
  for (const [id, {result, entry, revision}] of batches) {
    const batch = result.batch;
    const siblings = batches.filter(([, row]) => row.result.batch.result_id === batch.result_id);
    const index = siblings.findIndex(([other]) => other === id);
    const offset = siblings.slice(0, index).reduce((acc, [, row]) => acc + row.result.batch.returned_rows, 0);
    const pager = entry.querySelector(".batch-pages");
    const count = document.createElement("span");
    count.textContent = (batch.returned_rows ? offset + 1 + "–" + (offset + batch.returned_rows) : 0) +
      " من " + batch.filtered_total;
    pager.replaceChildren(count);
    if (revision !== null && revision !== selectionRevision) continue;
    if (index) pager.append(action("السابق", () => openPage(siblings[index - 1][0])));
    if (siblings[index + 1]) pager.append(action("التالي", () => openPage(siblings[index + 1][0])));
    else if (batch.next_cursor && newest?.[0] === id) pager.append(action("التالي", () =>
      send("الصفحة التالية من الأزواج", undefined,
        {action: "next_batch_page", query_key: batch.next_cursor.query_key, cursor_id: batch.next_cursor.feature_id})));
    if (newest?.[0] === id) pager.append(batchRefine());
  }
}

function openPage(id) {
  if (showTurn(id, false)) turns.get(id).entry.scrollIntoView({block: "nearest"});
}

function clearResults() {
  shownTurn = activeFeature = undefined;
  overlays.clearLayers();
  batchLines.clearLayers();
  distanceLines.clearLayers();
  resultMarkers.clear();
  document.querySelectorAll(".result-row[aria-pressed=true]").forEach((row) => row.setAttribute("aria-pressed", "false"));
}

function showTurn(id, fit, force = false) {
  const item = turns.get(id);
  if (!item || !hasMap(item.result)) return false;
  if (!force && item.revision !== null && item.revision !== selectionRevision) {
    mapStatus.textContent = "تخص هذه النتيجة تحديدًا سابقًا. أعد التحليل لعرض نتائج التحديد الحالي.";
    return false;
  }
  if (id === shownTurn) return true;
  clearResults();
  shownTurn = id;
  const result = item.result;
  const results = [...(result.features || []), ...(result.geometries || []).map((geometry) =>
    ({type: "Feature", geometry, properties: {}})).filter(({geometry}) =>
      geometry.type !== "LineString" || !result.features?.some(({properties}) => properties.line))];
  if (result.batch) {
    for (const {properties} of results) {
      if (properties.batch_source && properties.line) batchLines.addData(properties.line);
    }
  }
  overlays.addData(results);
  if (fit) {
    const bounds = overlays.getBounds();
    const center = selection?.center || result.scope?.area?.center;
    if (center) bounds.extend([center[1], center[0]]);
    if (bounds.isValid()) map.fitBounds(bounds, {maxZoom: 16, padding: [32, 32], animate: false});
  }
  if (result.features?.length === 1 && result.features[0].properties.line) {
    selectResult(result.features[0].properties.id, {restore: true});
  }
  queueView();
  return true;
}

function selectResult(id, {fromMap = false, restore = false} = {}) {
  const item = turns.get(shownTurn);
  const feature = item?.result.features.find(({properties}) => properties.id === id);
  if (!feature) return;
  activeFeature = id;
  distanceLines.clearLayers();
  if (feature.properties.line) {
    distanceLines.addData(feature.properties.line);
    if (item.result.batch) distanceLines.setStyle({weight: 5, dashArray: null});
    distanceLines.bringToFront();
  }
  for (const [featureId, marker] of resultMarkers) marker.getElement()?.classList.toggle("active-result", featureId === id);
  for (const row of item.entry.querySelectorAll("[data-feature]")) {
    row.setAttribute("aria-pressed", row.dataset.feature === id);
    if (fromMap && row.dataset.feature === id) row.scrollIntoView({block: "nearest"});
  }
  if (!restore && !fromMap) {
    const marker = resultMarkers.get(id);
    const extent = distanceLines.getBounds();
    if (extent.isValid() && item.result.batch) {
      map.fitBounds(extent, {maxZoom: 18, padding: [52, 52]});
    } else if (extent.isValid() && !map.getBounds().contains(extent)) map.fitBounds(extent, {maxZoom: 16, padding: [28, 28]});
    else if (marker && !map.getBounds().contains(marker.getLatLng())) map.panTo(marker.getLatLng());
  }
  queueView();
}

function sessionUrl(id = session) {
  return "/api/sessions/" + id;
}

function jsonOptions(method, body) {
  return {method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
}

function queueView() {
  if (restoring || !session) return;
  clearTimeout(viewTimer);
  viewTimer = setTimeout(() => flushView().catch((error) => { $("pending").textContent = error.message; }), 250);
}

function flushView(keepalive = false) {
  clearTimeout(viewTimer);
  viewTimer = undefined;
  if (restoring || !session) return viewWrites.catch(() => {});
  const center = map.getCenter();
  const url = sessionUrl() + "/view";
  const options = jsonOptions("PUT", {center: [center.lng, center.lat], zoom: map.getZoom(),
    layers: controls.filter((input) => input.checked).map((input) => input.value),
    selection: selection ?? null, selection_revision: selectionRevision,
    shown_turn: shownTurn ?? null, active_feature: activeFeature ?? null});
  options.keepalive = keepalive;
  viewWrites = viewWrites.catch(() => {}).then(() => request(url, options));
  return viewWrites;
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden" && viewTimer) flushView(true).catch(() => {});
});

async function refreshConversations() {
  const {sessions} = await request("/api/sessions");
  const menu = $("conversation-list");
  menu.replaceChildren(...sessions.map(({id, title, updated_at}) => new Option(
    updated_at ? `${title} · ${conversationDate.format(new Date(updated_at))}` : title, id)));
  if (session) menu.value = session;
  $("chat-title").textContent = sessions.find(({id}) => id === session)?.title || "المحادثة";
  return sessions;
}

function lockConversation(locked) {
  for (const id of ["send", "reset", "conversation-list", "rename", "delete"]) $(id).disabled = locked;
  document.querySelectorAll("[data-shortcut], #chat button, #batch-form button[type=submit]").forEach((button) => { button.disabled = locked; });
}

async function openConversation(id, startupList = []) {
  if (pending || restoring) return;
  restoring = true;
  lockConversation(true);
  try {
    await viewWrites.catch(() => {});
    let data = await request(sessionUrl(id));
    // Only at startup, skip empty drafts without removing them from the history.
    if (!data.history.length) {
      for (const other of startupList) {
        if (other.id === id) continue;
        const candidate = await request(sessionUrl(other.id));
        if (candidate.history.length) {
          data = candidate;
          break;
        }
      }
    }
    restoreConversation(data);
    await refreshConversations();
  } finally {
    restoring = false;
    lockConversation(false);
  }
}

function restoreConversation(data) {
  session = data.id;
  preference("aqark-session", session);
  pageCursor = data.page_cursor;
  const view = data.view;
  referenceName = data.reference_name;
  selectionRevision = data.selection_revision;
  selection = view.selection ?? undefined;
  selectionTouched = selectionRevision > 0 || Boolean(selection);
  vertices = selection?.kind === "polygon" ? selection.ring.slice(0, -1) : [];
  mode = undefined;
  $("finish").hidden = true;
  $("undo").hidden = selection?.kind !== "polygon";
  $("radius-field").hidden = selection?.kind !== "radius";
  $("radius").value = selection?.radius_m || 1000;
  $("map").classList.remove("selecting");
  document.querySelectorAll("[data-mode]").forEach((button) =>
    button.setAttribute("aria-pressed", button.dataset.mode === selection?.kind));
  map.closePopup();
  for (const input of controls) {
    input.checked = view.layers ? view.layers.includes(input.value) : input.defaultChecked;
    if (input.checked) displayLayers[input.value].addTo(map);
    else displayLayers[input.value].remove();
  }
  $("chat").replaceChildren();
  turns = new Map();
  lastPaged = undefined;
  clearResults();
  $("question").value = "";
  $("examples").hidden = data.history.length > 0;
  mapStatus.textContent = "اختر أداة تحديد، أو اسأل عن موقع بالاسم.";
  showSelection();
  map.setView(view.center ? [view.center[1], view.center[0]] : [31.93, 35.22], view.zoom ?? 11, {animate: false});
  refreshMap();
  for (const turn of data.history) {
    message(turn.question, "user");
    answer(turn.response, turn.id, turn.selection_revision, turn.is_next_page);
  }
  updatePages();
  if (view.shown_turn) {
    showTurn(view.shown_turn, !view.center, true);
    if (view.active_feature) selectResult(view.active_feature, {restore: true});
  }
}

async function fresh() {
  if (pending || restoring) return;
  restoring = true;
  lockConversation(true);
  try {
    const {id} = await request("/api/sessions", {method: "POST"});
    restoreConversation(await request(sessionUrl(id)));
    await refreshConversations();
  } finally {
    restoring = false;
    lockConversation(false);
  }
}

async function send(question, candidateId, shortcut) {
  if (pending || restoring || !session) return;
  if (mode === "polygon" && vertices.length && !selection) {
    mapStatus.textContent = "أغلق المضلع أولًا أو امسح الرسم للمتابعة.";
    $("question").value = question;
    return;
  }
  if (selection?.kind === "radius" && !syncRadius()) return;
  const sentSession = session;
  const sentSelectionRevision = selectionRevision;
  pending = true;
  $("examples").hidden = true;
  lockConversation(true);
  $("ask").setAttribute("aria-busy", "true");
  $("pending").textContent = "جارٍ التحليل محليًا…";
  const body = {question, candidate_id: candidateId, shortcut, merge_confirmed: $("confirmed-establishments").checked,
    ...(selectionTouched ? {selection: structuredClone(selection ?? null), selection_revision: sentSelectionRevision} : {})};
  message(question, "user");
  try {
    await flushView();
    const headers = {"Content-Type": "application/json"};
    const evidence = new URLSearchParams(location.search).get("evidence");
    if (evidence && /^UI-[A-Z0-9-]{1,36}$/.test(evidence)) headers["X-GeoMind-Evidence"] = evidence;
    const response = await request(sessionUrl(sentSession) + "/turns", {
      method: "POST", headers,
      body: JSON.stringify(body),
    });
    if (sentSession === session) {
      const current = sentSelectionRevision === selectionRevision && !response.stale;
      if (current) {
        pageCursor = response.page_cursor;
        if (response.resolved_selection) {
          referenceName = response.reference_name;
          selection = response.resolved_selection.selection;
          document.querySelectorAll("[data-mode]").forEach((button) =>
            button.setAttribute("aria-pressed", button.dataset.mode === "point"));
          selectionRevision = response.resolved_selection.selection_revision;
          selectionTouched = true;
          mode = undefined;
          vertices = [];
          $("finish").hidden = $("undo").hidden = $("radius-field").hidden = true;
          $("map").classList.remove("selecting");
          clearResults();
          showSelection();
        }
      }
      const revision = current ? selectionRevision : sentSelectionRevision;
      const entry = answer(response, response.turn_id, revision, shortcut?.action === "next_page");
      updatePages();
      if (current) {
        showTurn(response.turn_id, shortcut?.action !== "next_page");
        await flushView();
      }
      else entry.prepend("تغيّر التحديد أثناء التحليل. هذه نتيجة التحديد السابق.");
      if (response.status === "resource_unavailable") $("question").value ||= question;
      await refreshConversations();
    }
  } catch (error) {
    message(error.message, "assistant").dataset.status = "error";
  } finally {
    pending = false;
    $("ask").removeAttribute("aria-busy");
    $("pending").textContent = "";
    lockConversation(false);
  }
}

$("ask").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("question").value.trim();
  if (text && !pending) { $("question").value = ""; send(text); }
});
function reportError(error) { $("pending").textContent = error.message; }
$("reset").addEventListener("click", async () => {
  try { await flushView(); await fresh(); } catch (error) { reportError(error); }
});
$("conversation-list").addEventListener("change", async (event) => {
  const id = event.target.value;
  try { await flushView(); await openConversation(id); }
  catch (error) { event.target.value = session; reportError(error); }
});

let conversationAction;
function confirmConversation(operation) {
  const rename = operation === "rename";
  conversationAction = operation;
  $("dialog-title").textContent = rename ? "إعادة تسمية المحادثة" : "حذف المحادثة";
  $("name-field").hidden = !rename;
  $("conversation-name").required = rename;
  $("conversation-name").value = rename ? $("chat-title").textContent : "";
  $("dialog-message").textContent = rename ? "" : "هل تريد حذف هذه المحادثة ونتائجها المحفوظة؟";
  $("dialog-confirm").textContent = rename ? "حفظ الاسم" : "حذف";
  $("conversation-dialog").showModal();
  (rename ? $("conversation-name") : $("dialog-cancel")).focus();
}
$("rename").addEventListener("click", () => confirmConversation("rename"));
$("delete").addEventListener("click", () => confirmConversation("delete"));
$("dialog-cancel").addEventListener("click", () => $("conversation-dialog").close());
$("conversation-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const rename = conversationAction === "rename";
  const title = $("conversation-name").value.trim();
  if (rename && !title) return;
  $("dialog-confirm").disabled = true;
  try {
    await flushView();
    if (rename) {
      await request(sessionUrl(), jsonOptions("PATCH", {title}));
      await refreshConversations();
    } else {
      await request(sessionUrl(), {method: "DELETE"});
      session = undefined;
      preference("aqark-session", null);
      const [next] = await refreshConversations();
      if (next) await openConversation(next.id);
      else await fresh();
    }
    $("conversation-dialog").close();
  } catch (error) { $("dialog-message").textContent = error.message; }
  finally { $("dialog-confirm").disabled = false; }
});
const mergePreference = $("confirmed-establishments");
mergePreference.checked = preference("jiwarak-merge-confirmed") !== "no";
mergePreference.addEventListener("change", () => {
  preference("jiwarak-merge-confirmed", mergePreference.checked ? "yes" : "no");
});
for (const button of document.querySelectorAll("[data-shortcut]")) button.addEventListener("click", () => {
  const action = button.dataset.shortcut;
  send(button.textContent, undefined, {action, category: button.dataset.category,
    result_unit: action === "nearby" && $("confirmed-establishments").checked ? "establishment" : undefined});
});
const batchSelectors = {restaurant: "مطاعم", pharmacy: "صيدليات", school: "مدارس", healthcare: "مرافق صحية",
  clinic: "عيادات", hospital: "مستشفيات", building: "مبانٍ", road: "طرق", bank: "بنوك", landuse: "استعمالات الأرض"};
for (const [key, label] of Object.entries(batchSelectors)) {
  $("batch-source").add(new Option(label, key));
  $("batch-target").add(new Option(label, key));
}
$("batch-target").value = "pharmacy";
$("batch-source-radius").disabled = !$("batch-source").value;
$("batch-source").addEventListener("change", () => {
  $("batch-source-radius").disabled = !$("batch-source").value;
});
$("batch-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (pending || restoring || !session) return;
  const source = $("batch-source").value;
  send("ربط أقرب هدف لكل معلم", undefined, {action: "batch_start", batch_start: {
    source_selector: source || null, source_radius_m: source ? $("batch-source-radius").valueAsNumber || null : null,
    target_selector: $("batch-target").value, target_limit_m: $("batch-target-radius").valueAsNumber, page_size: 20,
  }});
  $("batch-controls").open = false;
});
for (const button of document.querySelectorAll("[data-question]")) button.addEventListener("click", () => {
  $("question").value = button.dataset.question;
  $("question").focus();
});

const board = $("map-board");
const expand = $("expand-map");
function resizeMap() {
  const active = document.fullscreenElement === board || board.classList.contains("map-expanded");
  expand.textContent = active ? "إنهاء ملء الشاشة" : "ملء الشاشة";
  expand.setAttribute("aria-pressed", active);
  requestAnimationFrame(() => { map.invalidateSize(); refreshMap(); });
}
expand.addEventListener("click", async () => {
  if (document.fullscreenElement === board) return document.exitFullscreen();
  if (board.classList.contains("map-expanded")) board.classList.remove("map-expanded");
  else {
    try { if (board.requestFullscreen) return await board.requestFullscreen(); }
    catch { /* Use the same local layout when browser fullscreen is unavailable. */ }
    board.classList.add("map-expanded");
  }
  resizeMap();
});
document.addEventListener("fullscreenchange", resizeMap);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && board.classList.contains("map-expanded")) {
    board.classList.remove("map-expanded");
    resizeMap();
  }
});

(async function start() {
  const ready = $("readiness");
  request("/api/health").then((health) => {
    const available = health.postgis && health.readonly && health.rag_index;
    ready.textContent = available ? "جاهز" : "جاهزية جزئية";
    ready.dataset.ready = String(Boolean(available));
    $("health").textContent = "PostGIS: " + (health.postgis ?? "غير متاح") +
      " · فهرس محلي: " + (health.rag_index ? "جاهز" : "غير متاح") +
      " · " + health.model + (health.thinking ? " · تفكير" : "") + " · تُفحص ذاكرة النموذج عند الطلب.";
  }).catch(() => { ready.textContent = "غير متصل"; $("health").textContent = "لم يتصل التطبيق المحلي."; });
  try {
    const available = await refreshConversations();
    const saved = preference("aqark-session") || preference("geomind-session", undefined, "sessionStorage");
    const target = available.find(({id}) => id === saved) || available[0];
    if (target) await openConversation(target.id, available);
    else await fresh();
  } catch (error) { reportError(error); }
})();
