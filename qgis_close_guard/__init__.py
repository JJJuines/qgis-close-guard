# -*- coding: utf-8 -*-


def classFactory(iface):
    from .close_guard import CloseGuardPlugin
    return CloseGuardPlugin(iface)
