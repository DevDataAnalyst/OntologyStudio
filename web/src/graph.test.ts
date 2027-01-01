import { describe, expect, it } from "vitest";
import { forwardRelationships, layout, positionsOf, toGraph } from "./graph";
import type { Onto } from "./types";

const onto: Onto = {
  ontology: { name: "Retail" },
  classes: {
    Sale: { role: "fact", data_properties: { a: {}, b: {} }, instance_count: 10, source_fqn: "c.s.fact_sale" },
    Customer: { role: "dimension", data_properties: { k: {} } },
    Region: { role: "dimension", data_properties: { k: {} } },
  },
  object_properties: {
    hasCustomer: { domain: "Sale", range: "Customer", cardinality: "many-to-one", inverse: "hasSales",
                   join: { from: ["fact_sale.customer_id"], to: ["dim_customer.customer_id"] } },
    hasSales: { domain: "Customer", range: "Sale", cardinality: "one-to-many", inverse: "hasCustomer" },
  },
  suggested_relationships: [
    { id: "s1", domain: "Customer", range: "Region", confidence: 0.6 },
    { id: "s2", domain: "Sale", range: "Region", confidence: 0.4, status: "rejected" },
  ],
  layout: { Sale: { x: 5, y: 6 } },
};

describe("graph", () => {
  it("draws one edge per relationship pair, from the join-owning side", () => {
    expect(forwardRelationships(onto).map(([pid]) => pid)).toEqual(["hasCustomer"]);
  });

  it("keeps the saved layout and places the rest", () => {
    const pos = layout(onto);
    expect(pos.Sale).toEqual({ x: 5, y: 6 });
    expect(pos.Customer).toBeDefined();
    expect(pos.Region).not.toEqual(pos.Customer);
  });

  it("shows open suggestions as dashed edges and hides rejected ones", () => {
    const g = toGraph(onto);
    expect(g.nodes.find((n) => n.id === "Sale")?.data).toMatchObject({ role: "fact", columns: 2, rows: 10 });
    expect(g.edges.map((e) => e.id)).toEqual(["rel:hasCustomer", "sug:s1"]);
    expect(toGraph(onto, false).edges).toHaveLength(1);
  });

  it("rounds positions for saving", () => {
    expect(positionsOf([{ id: "a", position: { x: 1.6, y: 2.2 } }])).toEqual({ a: { x: 2, y: 2 } });
  });
});
