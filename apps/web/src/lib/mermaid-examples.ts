// Ejemplos del editor de Mermaid (mermaid-a-svg y mermaid-a-png) y qué borrador se enseña al volver.

export const EXAMPLE_KEYS = [
  "flowchart",
  "sequence",
  "gantt",
  "class",
  "state",
  "er",
  "pie",
  "mindmap",
  "timeline",
] as const;
export type ExampleKey = (typeof EXAMPLE_KEYS)[number];

export const EXAMPLES: Record<"es" | "en", Record<ExampleKey, string>> = {
  es: {
    flowchart:
      "flowchart TD\n    A[Recibir pedido] --> B{¿Hay stock?}\n    B -->|Sí| C[Preparar envío]\n    B -->|No| D[Avisar al cliente]\n    C --> E([Entregado])\n    D --> F[Pedir al proveedor] --> B",
    sequence:
      "sequenceDiagram\n    actor Ana\n    participant Web\n    participant Banco\n    Ana->>Web: Pagar el pedido\n    Web->>Banco: Autorizar 49,90 €\n    Banco-->>Web: Autorizado\n    Web-->>Ana: Pedido confirmado",
    gantt:
      "gantt\n    title Reforma de la cocina\n    dateFormat YYYY-MM-DD\n    section Obra\n    Demolición      :a1, 2026-03-02, 3d\n    Fontanería      :a2, after a1, 4d\n    Electricidad    :a3, after a1, 3d\n    section Acabados\n    Alicatado       :b1, after a2, 5d\n    Muebles         :b2, after b1, 2d",
    class:
      'classDiagram\n    class Cliente {\n        +String nombre\n        +String correo\n        +hacerPedido()\n    }\n    class Pedido {\n        +Date fecha\n        +total() float\n    }\n    Cliente "1" --> "*" Pedido : hace',
    state:
      "stateDiagram-v2\n    [*] --> Borrador\n    Borrador --> Enviada : enviar\n    Enviada --> Pagada : cobrar\n    Enviada --> Vencida : pasa el plazo\n    Vencida --> Pagada : cobrar\n    Pagada --> [*]",
    er: "erDiagram\n    CLIENTE ||--o{ PEDIDO : hace\n    PEDIDO ||--|{ LINEA : contiene\n    PRODUCTO ||--o{ LINEA : aparece_en",
    pie: 'pie title Gastos del mes\n    "Alquiler" : 750\n    "Comida" : 320\n    "Transporte" : 90\n    "Ocio" : 140',
    mindmap:
      "mindmap\n  root((Viaje))\n    Transporte\n      Tren\n      Coche\n    Alojamiento\n      Hotel\n      Casa rural\n    Planes\n      Museos\n      Rutas",
    timeline:
      "timeline\n    title Historia de la empresa\n    2019 : Fundación\n    2021 : Primera tienda\n    2023 : Venta en línea\n    2025 : Expansión a Portugal",
  },
  en: {
    flowchart:
      "flowchart TD\n    A[Receive order] --> B{In stock?}\n    B -->|Yes| C[Prepare shipment]\n    B -->|No| D[Notify customer]\n    C --> E([Delivered])\n    D --> F[Order from supplier] --> B",
    sequence:
      "sequenceDiagram\n    actor Ann\n    participant Web\n    participant Bank\n    Ann->>Web: Pay for the order\n    Web->>Bank: Authorise £49.90\n    Bank-->>Web: Authorised\n    Web-->>Ann: Order confirmed",
    gantt:
      "gantt\n    title Kitchen refit\n    dateFormat YYYY-MM-DD\n    section Works\n    Demolition   :a1, 2026-03-02, 3d\n    Plumbing     :a2, after a1, 4d\n    Electrics    :a3, after a1, 3d\n    section Finishes\n    Tiling       :b1, after a2, 5d\n    Units        :b2, after b1, 2d",
    class:
      'classDiagram\n    class Customer {\n        +String name\n        +String email\n        +placeOrder()\n    }\n    class Order {\n        +Date date\n        +total() float\n    }\n    Customer "1" --> "*" Order : places',
    state:
      "stateDiagram-v2\n    [*] --> Draft\n    Draft --> Sent : send\n    Sent --> Paid : collect\n    Sent --> Overdue : deadline passes\n    Overdue --> Paid : collect\n    Paid --> [*]",
    er: "erDiagram\n    CUSTOMER ||--o{ ORDER : places\n    ORDER ||--|{ LINE : contains\n    PRODUCT ||--o{ LINE : appears_in",
    pie: 'pie title Monthly spending\n    "Rent" : 750\n    "Food" : 320\n    "Transport" : 90\n    "Leisure" : 140',
    mindmap:
      "mindmap\n  root((Trip))\n    Transport\n      Train\n      Car\n    Accommodation\n      Hotel\n      Cottage\n    Plans\n      Museums\n      Walks",
    timeline:
      "timeline\n    title Company history\n    2019 : Founded\n    2021 : First shop\n    2023 : Online sales\n    2025 : Expansion to Portugal",
  },
};

/** Ejemplo (de cualquier idioma) que coincide con el código, si lo es. */
function exampleOf(code: string): ExampleKey | null {
  for (const locale of ["es", "en"] as const) {
    const key = EXAMPLE_KEYS.find((k) => EXAMPLES[locale][k] === code.trim());
    if (key) return key;
  }
  return null;
}

/** El código es uno de los ejemplos sin tocar: no es un borrador que haya que recordar. */
export function isExample(code: string): boolean {
  return exampleOf(code) !== null;
}

/**
 * Código con el que se abre el editor. Un ejemplo sin tocar sale en el idioma de la página: antes, abrir la página en
 * español guardaba su ejemplo como borrador y la página en inglés enseñaba «Recibir pedido → ¿Hay stock?».
 */
export function draftToShow(draft: string | null, locale: "es" | "en"): string {
  if (!draft) return EXAMPLES[locale].flowchart;
  const key = exampleOf(draft);
  return key ? EXAMPLES[locale][key] : draft;
}
