import type { KnowledgePoint, LearningModule } from "../../types/tutor";

// Kahn traversal propagates the longest prerequisite distance. Re-bucket in
// source order so sibling placement never depends on edge discovery order.
export function dagLayout(modules: LearningModule[]) {
  const points = modules.flatMap(m => m.knowledge_points);
  const nodes = new Map(points.map(point => [point.id, {
    point, layer: 0, remaining: 0, children: [] as string[],
  }]));
  for (const node of nodes.values()) {
    for (const id of node.point.prerequisite_ids) {
      const parent = nodes.get(id);
      if (!parent) continue;
      parent.children.push(node.point.id);
      node.remaining++;
    }
  }
  const queue = [...nodes.values()].filter(n => !n.remaining);
  for (const node of queue) {
    for (const id of node.children) {
      const child = nodes.get(id)!;
      child.layer = Math.max(child.layer, node.layer + 1);
      if (--child.remaining === 0) queue.push(child);
    }
  }
  const layers: KnowledgePoint[][] = [];
  for (const { point, layer } of nodes.values()) (layers[layer] ??= []).push(point);
  const rows: KnowledgePoint[][] = [];
  layers.forEach(layer => {
    for (let i = 0; i < layer.length; i += 3) rows.push(layer.slice(i, i + 3));
  });
  return { rows, order: rows.flat(), layers };
}
