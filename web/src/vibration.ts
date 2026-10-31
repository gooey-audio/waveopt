import { api, followJob } from "./api";
import { lineChart, type Series } from "./charts";
import { hasFeature, isServerAvailable } from "./server";
import { runLocalVibration } from "./fem/local_job";
import { FEM_DOF_BUDGET, femDofs, femSeconds } from "./fem/budget";
import { VibrationView } from "./vibration_view";
import type { Design } from "./params";

const defaults = {
  material: { young_pa: 3e9, poisson: .3, density_kg_m3: 750, loss_factor: .04 },
  support: "clamped", edge_rotation_stiffness: 1000, driver_mass_kg: 1.5,
  braces: [] as any[], divisions: 10, modes: 64, pressure: "uniform", cavity_order: 3,
  cavity_loss_factor: .04, f_min: 20, f_max: 1000, n_freqs: 64, radiation: false, compare_unbraced: true,
};

function el<K extends keyof HTMLElementTagNameMap>(tag: K, text?: string, cls?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (text) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

export class VibrationPanel {
  readonly element = el("div", "", "card vibration-card");
  private controls = el("div");
  private output = el("div");
  private status = el("p", "Compare panel motion with and without internal tie braces.", "muted");
  private run = el("button", "Analyze vibration", "primary");
  private cancel = el("button", "Cancel");
  private stop: (() => void) | null = null;
  private job: string | null = null;
  private key = "";
  private controlsKey = "";
  private result: any = null;
  private request = 0;
  private localStop: (() => void) | null = null;
  private view: VibrationView | null = null;

  constructor(private getDesign: () => Design, private changed: () => void) {
    const title = el("h3", "Cabinet vibration");
    const row = el("div", "", "run-row");
    row.append(this.run, this.cancel);
    this.cancel.disabled = true;
    this.element.append(title, el("p", "Rectangular panels and axial tie braces. Panel edges are supported; cabinet rocking is not modelled. Runs in this browser, or on the local studio server when it is running.", "muted"), this.controls, row, this.status, this.output);
    this.run.onclick = () => this.submit();
    this.cancel.onclick = () => {
      if (this.localStop) this.localStop();
      else if (this.job) api(`/api/jobs/${this.job}`, { method: "DELETE" }).catch(() => {});
    };
  }

  /** The local studio server runs the solver (and wall radiation); otherwise this browser does. */
  private useServer(): boolean {
    return isServerAvailable() && hasFeature("physics");
  }

  refresh() {
    const d = this.getDesign();
    const available = d.cabinet?.source !== "upload" && d.box?.type !== "infinite_baffle";
    const st = this.settings();
    const dofs = femDofs(st);
    const browser = !this.useServer();
    const tooBig = browser && dofs > FEM_DOF_BUDGET;
    this.run.disabled = !available || tooBig || this.job !== null;
    this.run.title = !available
      ? "Use a rectangular parametric enclosure"
      : tooBig
        ? `${dofs} DOF exceeds the in-browser budget of ${FEM_DOF_BUDGET}`
        : browser
          ? `Runs in this browser (WebAssembly) · ≈ ${dofs} DOF · est. ${Math.max(1, Math.round(femSeconds(st)))} s`
          : "Runs on the local studio server";
    const ck = JSON.stringify(d.structure ?? {});
    if (ck !== this.controlsKey) { this.controlsKey = ck; this.buildControls(); }
    if (this.result && JSON.stringify(d) !== this.key) {
      this.output.hidden = true;
      this.status.textContent = "Design changed. Analyze again to update the vibration comparison.";
    } else if (this.result) this.output.hidden = false;
  }

  private settings(): any {
    const s = this.getDesign().structure ?? {};
    return { ...structuredClone(defaults), ...structuredClone(s), material: { ...defaults.material, ...s.material },
      braces: (s.braces ?? []).map((b: any) => ({axis:"x",u:.5,v:.5,width_mm:25,depth_mm:25,joint_stiffness_n_m:1e8,...b})) };
  }

  private buildControls() {
    const settings = this.settings();
    this.controls.replaceChildren();
    const details = el("details");
    details.open = true;
    details.append(el("summary", "Material, supports & braces"));
    const grid = el("div", "", "vibration-controls");
    const save = () => {
      this.getDesign().structure = structuredClone(settings);
      this.controlsKey = JSON.stringify(this.getDesign().structure);
      this.changed();
      this.refresh();
    };
    const number = (host: HTMLElement, label: string, object: any, field: string, min: number, max: number, step: number, scale = 1) => {
      const wrap = el("label", label);
      const input = el("input");
      input.setAttribute("aria-label",label);
      input.type = "number"; input.min = `${min}`; input.max = `${max}`; input.step = `${step}`;
      input.value = `${object[field]/scale}`;
      input.onchange = () => {
        if (!input.checkValidity() || !Number.isFinite(input.valueAsNumber)) { input.reportValidity(); return; }
        object[field] = input.valueAsNumber*scale; save();
      };
      wrap.append(input); host.append(wrap);
    };
    const select = (host: HTMLElement, label: string, object: any, field: string, options: [string,string][]) => {
      const wrap = el("label", label), input = el("select");
      input.setAttribute("aria-label",label);
      for (const [value,text] of options) { const o=el("option",text); o.value=value; input.append(o); }
      input.value = object[field]; input.onchange = () => { object[field]=input.value; save(); };
      wrap.append(input); host.append(wrap);
    };
    const toggle = (host: HTMLElement, label: string, field: string) => {
      const wrap=el("label", "", "vibration-check"), input=el("input"); input.type="checkbox"; input.checked=settings[field];
      input.onchange=()=>{settings[field]=input.checked; save();}; wrap.append(input,document.createTextNode(label)); host.append(wrap);
    };
    number(grid,"Young’s modulus (GPa)",settings.material,"young_pa",.1,300,.1,1e9);
    number(grid,"Density (kg/m³)",settings.material,"density_kg_m3",100,20000,10);
    number(grid,"Poisson ratio",settings.material,"poisson",.05,.45,.01);
    number(grid,"Structural loss factor",settings.material,"loss_factor",.001,.5,.001);
    number(grid,"Basket / magnet mass (kg)",settings,"driver_mass_kg",0,50,.1);
    select(grid,"Panel edge supports",settings,"support",[["clamped","Clamped"],["simply_supported","Simply supported"],["elastic","Rotation springs"]]);
    number(grid,"Edge rotation stiffness (N·m/rad/m)",settings,"edge_rotation_stiffness",0,1e8,100);
    details.append(grid,el("p","Defaults are illustrative MDF-like properties. Use measured material and joint values. Wall thickness comes from Cabinet settings.","muted"));
    const braces=el("div", "", "vibration-braces");
    const drawBraces = () => {
      braces.replaceChildren();
      settings.braces.forEach((b: any,i: number) => {
        const row=el("div","","vibration-brace");
        const header=el("div","","run-row");
        const remove=el("button","Remove"); remove.onclick=()=>{settings.braces.splice(i,1);save();drawBraces();};
        header.append(el("strong",`Tie brace ${i+1}`),remove); row.append(header);
        const fields=el("div","","vibration-controls");
        select(fields,"Connect panels",b,"axis",[["x","Left ↔ right (u: height, v: depth)"],["y","Bottom ↔ top (u: width, v: depth)"],["z","Front ↔ rear (u: width, v: height)"]]);
        number(fields,"u position (%)",b,"u",5,95,1,.01);
        number(fields,"v position (%)",b,"v",5,95,1,.01);
        number(fields,"Width (mm)",b,"width_mm",5,100,1);
        number(fields,"Depth (mm)",b,"depth_mm",5,100,1);
        number(fields,"Each end joint (N/m)",b,"joint_stiffness_n_m",1e3,1e12,1000);
        row.append(fields); braces.append(row);
      });
    };
    drawBraces();
    const add=el("button","+ Add tie brace"); add.onclick=()=>{
      if(settings.braces.length>=12)return;
      settings.braces.push({axis:"x",u:.5,v:.5,width_mm:25,depth_mm:25,joint_stiffness_n_m:1e8});save();drawBraces();
    };
    details.append(braces,add,el("p","Positions run from left / bottom / rear (0%) to right / top / front (100%). Braces use the panel material; keep them clear of the driver and port ducts.","muted"));
    toggle(details,"Compare against the same cabinet without braces", "compare_unbraced");
    const solver=el("details"); solver.append(el("summary","Analysis settings"));
    const sg=el("div","","vibration-controls");
    select(sg,"Internal pressure",settings,"pressure",[["uniform","Uniform · prescribed box pressure"],["coupled","Coupled · cavity, walls & driver"]]);
    number(sg,"Start frequency (Hz)",settings,"f_min",5,2000,1);
    number(sg,"End frequency (Hz)",settings,"f_max",10,3000,1);
    number(sg,"Frequency samples",settings,"n_freqs",8,256,1);
    number(sg,"Elements per panel edge",settings,"divisions",6,18,1);
    number(sg,"Retained structural modes",settings,"modes",12,160,1);
    number(sg,"Cavity order per axis",settings,"cavity_order",0,4,1);
    number(sg,"Cavity loss factor",settings,"cavity_loss_factor",.005,.5,.005);
    solver.append(sg);
    toggle(solver,"Calculate wall-only SPL with horn-bem (slower, local studio server only)","radiation");
    solver.append(el("p","Repeat with finer meshes, more modes and a denser frequency sweep before choosing a brace layout. Net box volume is held fixed in the comparison.","muted"));
    this.controls.append(details,solver);
  }

  private async submit() {
    const design=structuredClone(this.getDesign()), token=++this.request;
    this.stop?.(); this.localStop?.(); this.localStop=null; this.result=null; this.output.replaceChildren(); this.key=JSON.stringify(design);
    this.job="submitting";this.run.disabled=true; this.status.textContent="Submitting vibration analysis…";
    if(!this.useServer()){
      this.cancel.disabled=false;
      this.localStop=runLocalVibration(design,(event)=>this.onEvent(event,token));
      return;
    }
    try {
      const job=await api<any>("/api/box/vibration",{json:{design}});
      if(token!==this.request)return;
      this.job=job.id;this.cancel.disabled=false;
      this.stop=followJob(job.id,(event)=>this.onEvent(event,token));
    } catch(error:any){ this.status.textContent=`Analysis failed: ${error.message}`;this.job=null;this.refresh(); }
  }

  private onEvent(event: any, token: number) {
    if(token!==this.request)return;
    if(event.type==="status")this.status.textContent=event.message;
    if(event.type==="freq")this.status.textContent=`${event.stage}: ${event.done}/${event.total} frequencies`;
    if(event.type==="analysis"){
      this.result=event.analysis;
      this.status.textContent=`Vibration analysis complete${event.cached ? " (cached)" : event.solve_s ? ` in ${event.solve_s} s (this browser)` : ""}.`;
      this.renderResult();
    }
    if(["done","error","cancelled"].includes(event.type)){
      this.job=null;this.localStop=null;this.cancel.disabled=true;
      if(event.type==="error")this.status.textContent=`Analysis failed: ${event.message}`;
      if(event.type==="cancelled")this.status.textContent="Analysis cancelled.";
      this.refresh();
    }
  }

  private renderResult() {
    this.output.replaceChildren();this.output.hidden=false;
    const variants=Object.entries(this.result.variants) as [string,any][];
    const braced=this.result.variants.braced;
    this.output.append(el("p",`Braces: ${braced.brace_mass_kg.toFixed(3)} kg · ${braced.brace_volume_l.toFixed(3)} L displaced. Net volume remains as entered.`));
    this.view??=new VibrationView();
    this.output.append(el("h4","Wall vibration"),this.view.element);
    this.view.setResult(this.result);
    const makeChart=(title:string,key:string,unit:string,scale=1)=>{
      this.output.append(el("h4",title));const host=el("div");this.output.append(host);
      const series:Series[]=variants.filter(([,v])=>v[key]).map(([name,v],i)=>({name:name==="braced" ? "Current cabinet" : "Without braces",color:i===0 ? "#3987e5" : "#d95926",points:v.frequencies_hz.map((f:number,j:number)=>[f,v[key][j]*scale])}));
      lineChart(host,series,{yLabel:unit,yUnit:unit,yDigits:3});
    };
    makeChart("Area-averaged panel velocity (RMS)","panel_velocity_rms_mm_s","mm/s");
    makeChart("Largest panel displacement (peak)","peak_displacement_mm","µm",1000);
    if(braced.wall_spl_db)makeChart("Wall-only sound pressure · on axis, free space","wall_spl_db","dB SPL");
    const modeSelect=el("select"), variantSelect=el("select"), maps=el("div","","vibration-mode-maps");
    modeSelect.setAttribute("aria-label","Vibration mode");variantSelect.setAttribute("aria-label","Cabinet variant");
    for(const [name] of variants){const opt=el("option",name==="braced" ? "Current cabinet" : "Without braces");opt.value=name;variantSelect.append(opt);}
    const draw=()=>{
      const v=this.result.variants[variantSelect.value], index=Number(modeSelect.value)||0;
      maps.replaceChildren();
      for(const panel of v.panels){
        const item=el("div"), canvas=el("canvas");canvas.width=200;canvas.height=170;canvas.setAttribute("aria-label",`${panel.name} normalized mode shape`);
        const ctx=canvas.getContext("2d")!; const n=panel.divisions, values=panel.mode_shapes[index];
        const scale=150/Math.max(panel.width_mm,panel.height_mm), w=panel.width_mm*scale,h=panel.height_mm*scale;
        const ox=(200-w)/2,oy=(170-h)/2;
        for(let y=0;y<n;y++)for(let x=0;x<n;x++){
          const a=y*(n+1)+x,amp=(values[a]+values[a+1]+values[a+n+1]+values[a+n+2])/4;
          ctx.fillStyle=panel.tags[y*n+x]!==3 ? "#20201e" : `hsl(${amp<0 ? 24 : 210} 65% ${88-50*Math.abs(amp)}%)`;
          ctx.fillRect(ox+x*w/n,oy+(n-1-y)*h/n,w/n+.2,h/n+.2);
        }
        ctx.strokeStyle="#898781";ctx.strokeRect(ox,oy,w,h);
        if(variantSelect.value==="braced")for(const brace of this.result.settings.braces){
          const pair=brace.axis==="x" ? ["left","right"] : brace.axis==="y" ? ["bottom","top"] : ["front","rear"];
          if(!pair.includes(panel.name))continue;
          ctx.fillStyle="#161613";ctx.beginPath();ctx.arc(ox+brace.u*w,oy+(1-brace.v)*h,4,0,Math.PI*2);ctx.fill();
        }
        item.append(el("strong",panel.name),canvas);maps.append(item);
      }
    };
    const options=()=>{
      modeSelect.replaceChildren();
      this.result.variants[variantSelect.value].mode_frequencies_hz.slice(0,12).forEach((f:number,i:number)=>{const o=el("option",`Mode ${i+1} · ${f.toFixed(1)} Hz`);o.value=String(i);modeSelect.append(o);});draw();
    };
    modeSelect.onchange=draw;variantSelect.onchange=options;
    this.output.append(el("h4","Panel modes"),el("p","Normalized shapes, not physical displacement. Orange/blue show opposite motion; dots mark braces. Modes can change order between designs.","muted"),variantSelect,modeSelect,maps);
    options();
    const assumptions=el("details");assumptions.append(el("summary","Model assumptions & convergence"));
    for(const warning of braced.warnings)assumptions.append(el("p",warning,"muted"));
    const download=el("button","Download analysis JSON");download.onclick=()=>{
      const url=URL.createObjectURL(new Blob([JSON.stringify(this.result,null,2)],{type:"application/json"}));
      const a=el("a");a.href=url;a.download="cabinet-vibration.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    };
    this.output.append(assumptions,download);this.refresh();
  }
}
