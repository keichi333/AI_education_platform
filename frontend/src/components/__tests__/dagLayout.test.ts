import { expect, it } from "vitest";
import { dagLayout } from "../ingest/dagLayout";
import { fixture } from "./studioFixture";

it.each([
  { edges: [[],[0],[1]], layers: [[0],[1],[2]] },
  { edges: [[],[0],[0],[1,2],[0,3],[4]], layers: [[0],[1,2],[3],[4],[5]] },
  { edges: [[1],[],[1],[1],[1],[1],[0,3],[5],[7,6],[8]], layers: [[1],[0,2,3,4,5],[6,7],[8],[9]] },
  { edges: [[],[],[],[]], layers: [[0,1,2,3]] },
])("lays out $edges in stable, disjoint rows", ({ edges, layers }) => {
  const m = fixture().mastery_path.modules[0];
  const points = edges.map((parents, i) => ({
    ...m.knowledge_points[0], id: String(i), prerequisite_ids: parents.map(String),
  }));
  const layout = dagLayout([{ ...m, knowledge_points: points }]);
  expect(layout.layers.map(layer => layer.map(p => Number(p.id)))).toEqual(layers);
  expect(layout.rows.every(row => row.length <= 3)).toBe(true);
  expect(layout.rows.flat()).toEqual(layers.flat().map(i => points[i]));
});
