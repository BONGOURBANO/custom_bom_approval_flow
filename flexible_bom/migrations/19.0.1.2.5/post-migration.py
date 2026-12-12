# -*- coding: utf-8 -*-
"""flexible_bom 19.0.1.2.5: recalcula la cantidad entregada de los pedidos con kit
de despacho (la regla nueva está en models/sale_order_line_delivered.py).

El campo qty_delivered es calculado y guardado: Odoo no lo recalcula solo al
actualizar el módulo, por eso se fuerza acá para los pedidos confirmados que
tienen una línea de kit (producto con BOM flexible). También se recalcula el
estado de entrega del pedido, que depende de esa cantidad.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    kit_lines = env['sale.order.line'].with_context(active_test=False).search([
        ('product_id.is_flexible_bom', '=', True),
        ('state', '=', 'sale'),
    ])
    orders = kit_lines.order_id
    lines = orders.order_line.filtered(lambda l: l.qty_delivered_method == 'stock_move')
    before = {line.id: line.qty_delivered for line in lines}
    env.add_to_compute(lines._fields['qty_delivered'], lines)
    lines._recompute_recordset(['qty_delivered'])
    env.add_to_compute(orders._fields['delivery_status'], orders)
    orders._recompute_recordset(['delivery_status'])
    changed = sum(1 for line in lines if line.qty_delivered != before[line.id])
    _logger.info(
        "flexible_bom 19.0.1.2.5: entregado recalculado en %s pedidos con kit (%s líneas, %s cambiaron)",
        len(orders), len(lines), changed)
