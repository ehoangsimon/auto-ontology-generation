import { AfterViewInit, Component, ElementRef, OnDestroy, effect, inject, input, output, viewChild } from '@angular/core';
import Graph from 'graphology';
import Sigma from 'sigma';
import { ProjectStore } from '../core/project.store';

/** One class and its direct neighbours (parent, subclasses, related classes), with Sigma as in the knowledge-graph screens. */
@Component({
  selector: 'app-neighbour-graph',
  template: `<div #box class="box" role="img" [attr.aria-label]="'Classes reliées à ' + store.nameOf(center())"></div>`,
  styles: [`.box { width: 100%; height: 320px; background: #fafafb; border: 1px solid var(--line); border-radius: var(--radius); }`],
})
export class NeighbourGraphComponent implements AfterViewInit, OnDestroy {
  store = inject(ProjectStore);
  readonly center = input.required<string>();
  readonly pick = output<string>();
  private box = viewChild.required<ElementRef<HTMLDivElement>>('box');
  private sigma?: Sigma;
  private ready = false;
  private resize?: ResizeObserver;

  constructor() {
    effect(() => {
      this.center();
      this.store.model();
      this.store.lang();
      if (this.ready) this.draw();
    });
  }

  ngAfterViewInit(): void {
    this.ready = true;
    // drawn once the box is visible: inside a hidden tab it has no size yet
    this.resize = new ResizeObserver(() => {
      if (!this.box().nativeElement.offsetWidth) return;
      if (this.sigma) this.sigma.refresh(); else this.draw();
    });
    this.resize.observe(this.box().nativeElement);
    this.draw();
  }

  private draw(): void {
    const m = this.store.model();
    const c = this.store.cls(this.center());
    if (!m || !c || !this.box().nativeElement.offsetWidth) return;
    const g = new Graph({ multi: true, type: 'directed' });
    const blue = '#0052ff', brown = '#381a0a', grey = '#82828c';
    const node = (name: string, x: number, y: number, main = false) => {
      if (g.hasNode(name)) return;
      const k = this.store.cls(name);
      g.addNode(name, { x, y, label: this.store.label(k), size: main ? 14 : 9, color: k?.origin === 'category' ? brown : blue });
    };
    const near: { name: string; label: string; out: boolean; isa: boolean }[] = [];
    if (c.parent) near.push({ name: c.parent, label: 'est une sorte de', out: true, isa: true });
    m.classes.filter(k => k.parent === c.name).forEach(k => near.push({ name: k.name, label: 'est une sorte de', out: false, isa: true }));
    m.relations.filter(r => r.domain === c.name || r.range === c.name).forEach(r => {
      const out = r.domain === c.name;
      near.push({ name: out ? r.range : r.domain, label: this.store.label(r), out, isa: false });
    });
    node(c.name, 0, 0, true);
    const others = [...new Set(near.map(n => n.name).filter(n => n !== c.name))];
    others.forEach((name, i) => {
      const a = -Math.PI / 2 + (i * 2 * Math.PI) / Math.max(others.length, 1);
      node(name, Math.cos(a), Math.sin(a));
    });
    near.forEach(n => {
      const [s, t] = n.out ? [c.name, n.name] : [n.name, c.name];
      g.addDirectedEdge(s, t, { label: n.label, type: 'arrow', size: 2, color: n.isa ? grey : brown });
    });
    this.sigma?.kill();
    this.sigma = new Sigma(g, this.box().nativeElement, {
      renderEdgeLabels: true, labelSize: 12, edgeLabelSize: 11, labelColor: { color: '#222226' }, edgeLabelColor: { color: brown },
      defaultEdgeType: 'arrow', zIndex: true, stagePadding: 40,
    });
    this.sigma.on('clickNode', e => { if (e.node !== c.name) this.pick.emit(e.node); });
  }

  ngOnDestroy(): void { this.resize?.disconnect(); this.sigma?.kill(); }
}
