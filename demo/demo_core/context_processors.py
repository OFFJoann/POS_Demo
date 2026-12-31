def demo_info(request):
    state = getattr(request, 'demo_state', None)
    return {
        'demo_mode': True,
        'demo_outbox_count': len(state.outbox) if state is not None else 0,
    }
