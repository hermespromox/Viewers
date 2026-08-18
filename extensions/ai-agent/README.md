# OHIF AI Review extension

Research-only right panel for streaming AI-assisted image review. It sends the active viewport's JSON-safe state and an annotation-aware PNG over WebSocket; finding decisions use REST when identifiers are available.

Configure in the OHIF app config (no model/API secrets belong in the browser):

```js
window.config = {
  // ...normal OHIF config
  aiAgent: {
    wsUrl: 'ws://localhost:8000/ws/reviews',
    restUrl: 'http://localhost:8000/api',
  },
};
```

The localhost values shown are also the runtime fallbacks. The backend must authenticate/authorize requests and own any model-provider credentials.
