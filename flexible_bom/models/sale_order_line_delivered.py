# -*- coding: utf-8 -*-
"""Cantidad entregada en pedidos con «kit de despacho» (producto con BOM flexible).

Por qué hace falta
------------------
El circuito de BOM flexible (sale_order_approval._create_kit_stock_moves y el
wizard flexible.bom.wizard) arma el remito con los COMPONENTES del kit
(granulados, resinas, primer...) vinculados por ``sale_line_id`` a la línea del
kit (p. ej. [KIT-DESPACHO], precio 0), pero SIN ``bom_line_id``. Además, al
customizar la BOM se cancelan los remitos originales de las líneas que se
venden (Flexbongo en m², figuras, etc.).

Con eso el cálculo estándar de Odoo 19 da 0 en todas las líneas:

* sale_stock solo suma movimientos del MISMO producto de la línea;
* sale_mrp (kits) solo reconoce componentes por ``bom_line_id`` y, si falta en
  algún componente, devuelve 0 (``_compute_kit_quantities``).

Regla nueva (solo para pedidos que tienen una línea de kit de despacho)
----------------------------------------------------------------------
* Avance del kit = despachado neto / (despachado neto + pendiente), sobre los
  movimientos de las líneas de kit y de las líneas que el remito agregó en
  cero (componentes sumados a mano), en la unidad de cada componente. Los
  remitos validados sin backorder cuentan completos; las devoluciones con
  «actualizar cantidades en el pedido» (``to_refund``) restan; un movimiento
  sin remito (``picking_id`` vacío) no cuenta como pendiente.
* Línea de kit: entregado = cantidad × avance del kit.
* Línea de bienes del pedido (no servicio, cantidad > 0): entregado =
  mínimo entre (cantidad × avance del kit) y (cantidad − lo que tenga en remitos
  propios pendientes), y nunca menos de lo que ya da el cálculo estándar con
  sus propios remitos validados. Siempre entre 0 y la cantidad pedida.
* Servicios, anticipos y líneas agregadas en cero por el remito: sin cambios.

No cambia la facturación: los productos se facturan por cantidad pedida
(``invoice_policy = 'order'``) y el entregado nunca supera lo pedido (no
genera «upselling»). Respeta el contexto ``accrual_entry_date`` (cálculo a
una fecha, p. ej. ingresos a devengar al cierre).
"""

from odoo import api, fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    @api.depends(
        'order_id.order_line.move_ids.state',
        'order_id.order_line.move_ids.quantity',
        'order_id.order_line.move_ids.product_uom_qty',
        'order_id.order_line.move_ids.picking_id',
        'order_id.order_line.product_uom_qty',
        'order_id.order_line.product_id',
    )
    def _compute_qty_delivered(self):
        return super()._compute_qty_delivered()

    def _is_dispatch_kit_line(self):
        self.ensure_one()
        return bool(
            not self.display_type
            and self.product_id.is_flexible_bom
            and self.product_id.type == 'consu'
        )

    def _dispatch_kit_progress(self):
        """``self``: líneas de material de un pedido (kit + agregadas en cero). Devuelve el avance entre 0 y 1."""
        accrual_date = self.env.context.get('accrual_entry_date')
        if accrual_date:
            accrual_date = fields.Date.from_string(accrual_date)
        done = pending = 0.0
        moves = self.move_ids.filtered(
            lambda m: m.state != 'cancel' and m.location_dest_usage != 'inventory')
        for move in moves:
            is_done = move.state == 'done' and (
                not accrual_date
                or fields.Date.context_today(move, move.date) <= accrual_date)
            if move.location_dest_usage == 'customer':
                if is_done:
                    done += move.product_uom._compute_quantity(
                        move.quantity, move.product_id.uom_id, rounding_method='HALF-UP', raise_if_failure=False)
                elif move.picking_id:
                    pending += move.product_qty
            elif move.location_usage == 'customer' and is_done and move.to_refund:
                done -= move.product_uom._compute_quantity(
                    move.quantity, move.product_id.uom_id, rounding_method='HALF-UP', raise_if_failure=False)
        if done <= 0.0:
            return 0.0
        return min(done / (done + pending), 1.0)

    def _own_pending_qty(self):
        """Cantidad de la línea en remitos propios todavía no entregados (en su unidad)."""
        self.ensure_one()
        accrual_date = self.env.context.get('accrual_entry_date')
        if accrual_date:
            accrual_date = fields.Date.from_string(accrual_date)
        qty = 0.0
        for move in self.move_ids:
            if move.state == 'cancel' or move.location_dest_usage != 'customer' or not move.picking_id:
                continue
            if move.state == 'done' and (
                    not accrual_date
                    or fields.Date.context_today(move, move.date) <= accrual_date):
                continue
            qty += move.product_uom._compute_quantity(
                move.product_uom_qty, self.product_uom_id, rounding_method='HALF-UP', raise_if_failure=False)
        return qty

    def _prepare_qty_delivered(self):
        delivered_qties = super()._prepare_qty_delivered()
        progress_by_order = {}
        for line in self:
            if (line.state != 'sale' or line.qty_delivered_method != 'stock_move' or line.display_type
                    or line.is_downpayment or line.product_uom_qty <= 0
                    or line.product_id.type != 'consu'):
                continue
            order = line.order_id
            if order not in progress_by_order:
                kit_lines = order.order_line.filtered(lambda l: l._is_dispatch_kit_line())
                # Material despachado: líneas de kit + líneas agregadas en cero por el remito
                # (componentes sumados a mano al remito del kit).
                material_lines = kit_lines | order.order_line.filtered(
                    lambda l: not l.display_type and not l.is_downpayment
                    and l.product_id.type == 'consu' and l.product_uom_qty == 0)
                progress_by_order[order] = material_lines._dispatch_kit_progress() if kit_lines else None
            progress = progress_by_order[order]
            if progress is None:
                continue  # pedido sin kit de despacho: cálculo estándar
            ordered = line.product_uom_qty
            if line._is_dispatch_kit_line():
                qty = ordered * progress
            else:
                qty = min(ordered * progress, ordered - line._own_pending_qty())
                qty = max(qty, delivered_qties.get(line, 0.0))
            qty = min(max(qty, 0.0), ordered)
            delivered_qties[line] = line.product_uom_id.round(qty)
        return delivered_qties
