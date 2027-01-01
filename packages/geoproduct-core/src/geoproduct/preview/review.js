(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const data = JSON.parse($("dataset").textContent);
  const {rows, sources, evidence, tiles} = data;
  const byId = new Map(evidence.map(item => [item.id, item]));
  const credits = new Map(sources.map(source => [source.id, source]));
  const palettes = {
    confidence: {high:"#007863", medium:"#b96908", low:"#cb3748", unresolved:"#7246a3", unscored:"#566777"},
    match: {exact:"#007863", probable:"#2165b5", ambiguous:"#b96908", approximate_point:"#8346ad", none:"#cb3748", unchecked:"#566777"}
  };
  let mode = data.color, map, popup, active = -1, enabled = false;
  const label = key => key.replaceAll("_", " ");
  const node = (tag, text) => {
    const el = document.createElement(tag);
    el.textContent = text;
    return el;
  };
  const dot = key => {
    const el = node("i", "");
    el.style.background = palettes[mode][key];
    return el;
  };
  const bounds = geometry => {
    const points = [];
    function visit(g) {
      if (g.geometries) return g.geometries.forEach(visit);
      function add(p) { if (typeof p[0] === "number") points.push(p); else p.forEach(add); }
      add(g.coordinates);
    }
    visit(geometry);
    return points.reduce((b,[x,y]) => [Math.min(x,b[0]),Math.min(y,b[1]),Math.max(x,b[2]),Math.max(y,b[3])], [180,90,-180,-90]);
  };
  const boxes = rows.map(r => r.geometry && bounds(r.geometry));
  const mapped = boxes.filter(Boolean);
  const extent = mapped.reduce((b,p) => [Math.min(b[0],p[0]),Math.min(b[1],p[1]),Math.max(b[2],p[2]),Math.max(b[3],p[3])], [180,90,-180,-90]);
  const fit = () => {
    if (map && mapped.length) map.fitBounds(extent, {padding:88,maxZoom:17,duration:0});
  };
  const credit = s => [s.title,s.licence || "Unknown rights",s.attribution].filter(Boolean).join(" · ");
  $("title").textContent = data.title;
  $("totals").textContent = mapped.length + " / " + rows.length + " located";
  $("mode").value = mode;
  function attribution() {
    const notes = [...new Set(sources.map(credit))];
    if (enabled) notes.unshift(tiles.credit);
    $("attribution").textContent = notes.join(" | ") || "No source credits supplied";
    $("network").textContent = enabled ? "Tiles on" : "Offline · No basemap";
  }
  attribution();
  function dialog(content) {
    $("details").replaceChildren(content);
    document.querySelector("dialog").showModal();
  }
  $("credits").onclick = () => {
    const info = node("div","");
    info.append(node("h2","Sources & credits"));
    for (const s of sources) info.append(node("h3",s.id),node("p",credit(s)),node("p",s.url_or_ref));
    if (tiles) info.append(node("h3","Optional basemap"),node("p",tiles.credit),node("p",tiles.url));
    info.append(node("h3","MapLibre GL JS 5.24.2"),node("pre",$("license").content.textContent));
    dialog(info);
  };
  // A source-space wireframe, separate from the tiled plan view. Never
  // interpolate a Z for tile cuts or assume a vertical reference system.
  function wireframe(geometry) {
    const c = geometry.coordinates;
    const paths = {
      Point: () => [[c]], MultiPoint: () => c.map(p => [p]),
      LineString: () => [c], MultiLineString: () => c,
      Polygon: () => c, MultiPolygon: () => c.flat()
    }[geometry.type]();
    if (paths[0][0].length !== 3) return null;
    const [w,s,e,n] = bounds(geometry);
    let low = Infinity, high = -Infinity;
    for (const path of paths) for (const p of path) {
      low = Math.min(low,p[2]); high = Math.max(high,p[2]);
    }
    const panel = node("section","");
    const canvas = document.createElement("canvas");
    canvas.width = 248; canvas.height = 192;
    canvas.setAttribute("aria-label","Rotatable XYZ wireframe");
    const angle = document.createElement("input");
    angle.type = "range"; angle.min = "0"; angle.max = "360"; angle.value = "35";
    angle.setAttribute("aria-label","Rotate XYZ view");
    const scale = Math.max(e-w,n-s) || 1;
    const height = Math.max(Math.abs(low),Math.abs(high)) || 1;
    const mid = (low/height + high/height)/2;
    const span = high/height - low/height || 1;
    function draw() {
      const ctx = canvas.getContext("2d");
      const a = Number(angle.value)*Math.PI/180;
      const cos = Math.cos(a), sin = Math.sin(a);
      ctx.clearRect(0,0,248,192);
      ctx.strokeStyle = "#08756b"; ctx.fillStyle = "#215899"; ctx.lineWidth = 2;
      for (const path of paths) {
        ctx.beginPath();
        path.forEach(([lon,lat,z],i) => {
          const x = (lon-(w+e)/2)/scale, y = (lat-(s+n)/2)/scale;
          const u = 124+150*(x*cos-y*sin);
          const v = 96-62*(x*sin+y*cos)-90*(z/height-mid)/span;
          if (i) ctx.lineTo(u,v); else ctx.moveTo(u,v);
          ctx.fillRect(u-2,v-2,4,4);
        });
        ctx.stroke();
      }
    }
    panel.append(node("h3","Source XYZ"),canvas,angle,
      node("p","Z range "+low+" to "+high+". Relative view. Longitude and latitude in degrees, Z scaled separately. No assumed units."));
    angle.oninput = draw;
    draw();
    return panel;
  }
  function details(r) {
    const el = node("div","");
    el.append(node("h2",r.name),node("p",r.id+" · "+r.status),
      node("p","Confidence: "+r.confidence+" · Building: "+label(r.match)),
      node("p",[r.kind,r.basis,r.method].filter(Boolean).join(" · ")));
    if (data.inspectXYZ && r.geometry) {
      const panel = wireframe(r.geometry);
      if (panel) el.append(panel);
    }
    if (r.conflicts.length) el.append(node("p","Conflicts: "+r.conflicts.join(", ")));
    for (const line of [...r.reasons,...r.matchReasons,...r.limits]) el.append(node("p",line));
    el.append(node("h3","Evidence · "+r.refs.length));
    if (!r.refs.length) el.append(node("p","No linked evidence"));
    appendEvidence(el,r.refs);
    if (r.inputRefs.length) {
      el.append(node("h3","Input location evidence"));
      appendEvidence(el,r.inputRefs);
    }
    return el;
  }
  function appendEvidence(el,refs) {
    for (const ref of refs) {
      const ev = byId.get(ref);
      if (!ev) { el.append(node("p","Missing evidence: "+ref)); continue; }
      const source = credits.get(ev.source_id);
      el.append(node("h3",ref+" · "+ev.supports.join(", ")),
        node("p",source ? credit(source) : "Missing source: "+ev.source_id));
      if (ev.locator) el.append(node("p",ev.locator));
      if (ev.excerpt) el.append(node("p",label(ev.excerpt_check)+": "+ev.excerpt));
      if (ev.note) el.append(node("p",ev.note));
    }
  }
  function inspect(i,position) {
    active = i;
    document.querySelectorAll("#list button").forEach(b=> b.setAttribute("aria-current",String(+b.value===i)));
    if (popup) popup.remove();
    if (!map || !boxes[i] || !map.isStyleLoaded()) return dialog(details(rows[i]));
    const [w,s,e,n] = boxes[i];
    const center = [(w+e)/2,(s+n)/2];
    if (!position) map.jumpTo({center});
    popup = new maplibregl.Popup({maxWidth:"min(345px,85vw)",offset:10})
      .setLngLat(position || center).setDOMContent(details(rows[i])).addTo(map);
  }
  function list() {
    const query = $("filter").value.toLowerCase();
    const counts = {};
    const buttons = [];
    rows.forEach((r,i) => {
      const key = r[mode];
      counts[key]=(counts[key]||0)+1;
      if (!(r.name+" "+r.id).toLowerCase().includes(query)) return;
      const b = node("button",r.name);
      b.value = i;
      b.setAttribute("aria-current",String(active===i));
      b.prepend(dot(key));
      b.append(node("small",label(key)+" · "+(r.geometry ? r.status : "no geometry")));
      b.onclick = () => inspect(i);
      buttons.push(b);
    });
    $("list").replaceChildren(...buttons);
    $("legend").replaceChildren(...Object.keys(palettes[mode]).filter(k=>counts[k]).map(k=>{
      const el=node("span",label(k)+" "+counts[k]); el.prepend(dot(k)); return el;
    }));
  }
  const color = () => ["match",["get",mode],...Object.entries(palettes[mode]).flat(),"#566777"];
  $("mode").onchange = () => {
    mode = $("mode").value;
    list();
    if (map && map.getLayer("places")) {
      for (const [id,paint] of [["places","circle-color"],["areas","fill-color"],["edges","line-color"]])
        map.setPaintProperty(id,paint,color());
    }
  };
  $("filter").oninput=list;
  $("fit").onclick=fit;
  list();
  const notice = text => { $("notice").textContent=text; $("notice").hidden=!text; };
  try {
    map = new maplibregl.Map({
      container:"map",attributionControl:false,renderWorldCopies:false,
      style:{version:8,sources:{},layers:[{id:"paper",type:"background",paint:{"background-color":"#edf3f5"}}]}
    });
    map.addControl(new maplibregl.ScaleControl({unit:"metric"}),"bottom-left");
    map.addControl(new maplibregl.NavigationControl({showCompass:false}));
    map.on("error",()=>notice("Map or tiles unavailable. Review the record list."));
    map.on("load",()=>{
      fit();
      const tiled = Boolean(data.vectorTiles);
      if (tiled) {
        maplibregl.addProtocol("review", async ({url}) => {
          const key = url.slice("review://".length);
          const raw = Object.hasOwn(data.vectorTiles, key) ? data.vectorTiles[key] : "";
          return {data: Uint8Array.from(atob(raw), c => c.charCodeAt(0)).buffer};
        });
        map.addSource("records", {type:"vector", tiles:["review://{z}/{x}/{y}"], minzoom:0, maxzoom:10});
      } else map.addSource("records",{type:"geojson",data:{type:"FeatureCollection",features:rows.flatMap((r,i)=>r.geometry?[{
        type:"Feature",geometry:r.geometry,properties:{index:i,confidence:r.confidence,match:r.match}
      }]:[])}});
      map.addLayer({id:"areas",source:"records",...(tiled ? {"source-layer":"records"} : {}),type:"fill",filter:["==","$type","Polygon"],paint:{"fill-color":color(),"fill-opacity":0.34}});
      map.addLayer({id:"edges",source:"records",...(tiled ? {"source-layer":"records"} : {}),type:"line",filter:["!=","$type","Point"],paint:{"line-color":color(),"line-width":2.4}});
      map.addLayer({id:"places",source:"records",...(tiled ? {"source-layer":"records"} : {}),type:"circle",filter:["==","$type","Point"],paint:{"circle-radius":8,"circle-color":color(),"circle-stroke-color":"#ffffff","circle-stroke-width":2}});
      map.on("click",e=>{
        const [hit]=map.queryRenderedFeatures(e.point,{layers:["places","edges","areas"]});
        if (hit) inspect(hit.properties.index,e.lngLat);
      });
      if (mapped.length <= 40) {
        const labels=[];
        rows.forEach((r,i)=>{
          if (r.geometry?.type !== "Point") return;
          const el=node("span",r.name);
          el.className="place-label";
          new maplibregl.Marker({element:el,anchor:"top",offset:[0,12]})
            .setLngLat(r.geometry.coordinates).addTo(map);
          labels.push(el);
        });
        function avoidOverlap() {
          const shown=[];
          for(const el of labels){
            const b=el.getBoundingClientRect();
            const hit=shown.some(a=>b.left<a.right+6 && b.right>a.left-6 && b.top<a.bottom+2 && b.bottom>a.top-2);
            el.style.visibility=hit?"hidden":"visible";
            if(!hit) shown.push(b);
          }
        }
        map.on("moveend",()=>requestAnimationFrame(avoidOverlap));
        requestAnimationFrame(avoidOverlap);
      }
      notice(mapped.length ? "" : "No located records. Review the list.");
      if (!tiles) return;
      maplibregl.addProtocol("approved",async ({url},controller)=>{
        const coords=/^approved:\/\/(\d+)\/(\d+)\/(\d+)$/.exec(url);
        if (!enabled || !coords) throw Error("Tile disabled");
        const target=tiles.url.replace("{z}",coords[1]).replace("{x}",coords[2]).replace("{y}",coords[3]);
        const response=await fetch(target,{credentials:"omit",redirect:"error",referrerPolicy:"no-referrer",signal:controller.signal});
        if (!response.ok) throw Error("Tile unavailable");
        return {data:await response.arrayBuffer()};
      });
      $("toggle").hidden=false;
      $("toggle").onclick=()=>{
        if (!enabled && !confirm("Send tile coordinates to "+new URL(tiles.url).origin+"? This reveals the viewed area.")) return;
        enabled=!enabled;
        if (enabled) {
          map.addSource("tiles",{type:"raster",tiles:["approved://{z}/{x}/{y}"],tileSize:256});
          map.addLayer({id:"base",type:"raster",source:"tiles"},"areas");
        } else {map.removeLayer("base"); map.removeSource("tiles"); notice("");}
        $("toggle").textContent=enabled?"Disable tiles":"Enable tiles";
        attribution();
      };
    });
  } catch {
    map=null;
    notice("WebGL unavailable. Select a record to inspect its evidence.");
  }
})();
