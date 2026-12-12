# Changelog

## 19.0.1.2.5 (2026-12-12)

- Cantidad entregada de los pedidos con kit de despacho (producto con BOM flexible,
  p. ej. [KIT-DESPACHO]). Antes daba 0 en todas las líneas porque el remito se arma
  con los componentes del kit vinculados a la línea del kit sin `bom_line_id`, y los
  remitos originales de los productos vendidos se cancelan al customizar la BOM.
  Ahora:
  - kit: entregado = cantidad × avance del despacho (despachado / despachado + pendiente
    en remitos; remito validado sin backorder = completo);
  - bienes del pedido (Flexbongo m², figuras...): cantidad × avance, menos lo que tengan
    en remitos propios pendientes;
  - servicios, anticipos y líneas agregadas en cero por el remito: sin cambios.
  No cambia la facturación (todo se factura por cantidad pedida). Respeta
  `accrual_entry_date`. Nueva dependencia: `sale_mrp`.
- Post-migración: recalcula el entregado y el estado de entrega de los pedidos
  confirmados con kit.
