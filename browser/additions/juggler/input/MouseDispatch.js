/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

"use strict";

/**
 * The one place in the parent process that dispatches synthesized mouse input.
 *
 * It exists because the alternative did not work. Between 2026-04 and 2026-09,
 * four separate deadlocks shipped -- exact-edge coordinates (#225), humanized
 * trajectory points that bypassed the endpoint's guard (#677/#225), a
 * zero-displacement move, and the top-edge row (#751/#752) -- each fixed by
 * adding one more coordinate guard at one more call site. The guards were
 * correct; the arithmetic behind them was copied per call site, so every new
 * dispatch site was a fresh chance to get it wrong, and every mistake cost the
 * whole browser process.
 *
 * THE INVARIANT
 *   A synthesized input event whose ack we await must reach the content
 *   renderer -- and when it does not, we must stop waiting.
 *
 * Nothing else in juggler may call jugglerSendMouseEvent / sendWheelEvent or do
 * browser-relative coordinate arithmetic; scripts/check-input-dispatch.py fails
 * the build if it does. See docs/input-dispatch.md.
 */

/**
 * How long to wait for a juggler-mouse-event-hit-renderer ack before giving up.
 *
 * Measured on v152.0.4-beta.30, headless Linux, over 1000+ dispatches:
 *
 *   content main thread        p50     p99     max
 *   idle                       0ms     1ms     12ms
 *   busy (8ms burned/event)    8ms     9ms     12ms
 *   blocked (3s sync script)   0ms     1ms     2849ms
 *
 * Typical latency is three orders of magnitude below this. The deadline is not
 * sized by the typical case though: the ack is delivered FROM the content main
 * thread, so it inherits any block on it, and block length is page-controlled
 * and unbounded. Pages that block for seconds are the normal case on the
 * targets Camoucat exists to handle. Sizing this near the p99 would silently
 * drop real input on merely-slow pages -- a correctness bug wearing the exact
 * costume of the deadlock it replaces. Waiting too long costs a few seconds
 * once and then recovers; waiting too little costs input loss that nobody can
 * diagnose. So: well above the slowest legitimate ack, not near the typical one.
 */
export const kAckDeadlineMs = 5000;

// The fastest stock pointer measured leaving the page, less a pixel for
// rounding the last move and the exit (context/measure-kit/exit-from-rest).
const kMaxPointerPxPerMs = 14;

const {Helper} = ChromeUtils.importESModule('resource://gre/modules/juggler/Helper.js');
const {setTimeout} = ChromeUtils.importESModule('resource://gre/modules/Timer.sys.mjs');
const helper = new Helper();

function warnUndelivered(eventType, x, y, box, deadlineMs) {
  dump(
    `[juggler] WARN ${eventType} at (${x}, ${y}) was not delivered to the ` +
    `renderer after ${deadlineMs}ms; dropping it (browser rect ` +
    `${box.width}x${box.height} at +${box.left}+${box.top})\n`
  );
}

export class MouseDispatch {
  /**
   * @param {Window} win chrome window owning the browser element.
   * @param {DOMRect} boundingBox the browser element's rect, already measured.
   * @param {object} eventArgs button / clickCount / modifiers / buttons.
   * @param {Element} [browser] the browser element, when the rect is to be
   *     measured again before each dispatch (forBrowser).
   */
  constructor(win, boundingBox, {button = 0, clickCount = 0, modifiers = 0, buttons = 0} = {}, browser = null) {
    this._win = win;
    this._args = {button, clickCount, modifiers, buttons};
    this._browser = browser;
    this._measured(boundingBox);
  }

  _measured(boundingBox) {
    this._box = boundingBox;

    // Snap onto whole pixels fully inside the browser element. Its origin and
    // size can be fractional, and a rounded point on either boundary belongs
    // to chrome rather than content, so no renderer ack arrives (#751, #752).
    this._originX = Math.ceil(boundingBox.left);
    this._originY = Math.ceil(boundingBox.top);
    this._limitX = Math.ceil(boundingBox.left + boundingBox.width) - 1;
    this._limitY = Math.ceil(boundingBox.top + boundingBox.height) - 1;
  }

  static forBrowser(win, linkedBrowser, eventArgs) {
    return new MouseDispatch(win, linkedBrowser.getBoundingClientRect(), eventArgs, linkedBrowser);
  }

  /**
   * Measure the browser rect again. Every dispatch does this synchronously
   * before converting its point (docs/input-dispatch.md, "A fresh rect"): one
   * MouseDispatch serves a whole humanized move, whose steps are dispatched
   * over hundreds of ms, and the browser can move in the window meanwhile.
   *
   * Measured 2026-10-31 (~1 in 4 runs): a window smaller
   * than the chrome plus the viewport, as a 1366x768 screen draw gives a
   * 1000x700 viewport, leaves Juggler's .browserStack scrolling the browser,
   * and while it was overflow: auto a wheel turn scrolled it by the overflow
   * over ~130ms (TargetRegistry.updateViewportSize). A move that started
   * meanwhile kept the rect from its start, so every later point, the
   * destination included, reached the page shifted by the scroll (13-84 px):
   * moves nothing planned, a move that missed its target, and the
   * next click's mousedown away from the last mousemove, which a real mouse
   * never does. The chrome can still move the browser mid-move (a toolbar
   * changing height, the fullscreen toolbox sliding away).
   */
  _remeasure() {
    if (this._browser)
      this._measured(this._browser.getBoundingClientRect());
  }

  /**
   * Is this relative point in the part of the browser the window shows? The
   * browser is clipped by its .browserStack, which scrolls when the window is
   * too small for the viewport (TargetRegistry.updateViewportSize); a point
   * in the clipped band lands on chrome and is never acked.
   */
  _isShown(x, y) {
    const stack = this._browser?.closest('.browserStack');
    if (!stack)
      return true;
    const clip = stack.getBoundingClientRect();
    const {x: absX, y: absY} = this.toAbsolute(x, y);
    return absX >= Math.ceil(clip.left) && absX <= Math.ceil(clip.left + clip.width) - 1 &&
           absY >= Math.ceil(clip.top) && absY <= Math.ceil(clip.top + clip.height) - 1;
  }

  /**
   * Bring a relative point into the shown part of the browser, as
   * Page.dispatchMouseEvent does before it measures, when it has scrolled out
   * since: a move's destination is always dispatched.
   */
  async _reveal(x, y) {
    this._remeasure();
    if (!this._browser || this._isShown(x, y))
      return;
    this._browser.scrollRectIntoViewIfNeeded(x, y, 0, 0);
    if (this._win.windowUtils.flushApzRepaints())
      await helper.awaitTopicWithin('apz-repaints-flushed', kAckDeadlineMs);
  }

  get boundingBox() {
    return this._box;
  }

  /**
   * Is this relative point inside the content viewport at all?
   *
   * The far edges are exclusive: a point at exactly x == width or y == height
   * lies on the opposite boundary row and fires as an exit event, so it must be
   * treated as out-of-viewport rather than dispatched (#225). The near edges are
   * inclusive -- 0 is a legitimate coordinate a caller may ask for, and the
   * constructor's snap is what makes it safe to dispatch.
   */
  isInViewport(x, y) {
    return x >= 0 && y >= 0 && x < this._box.width && y < this._box.height;
  }

  /**
   * The device pixels inside the CSS pixel holding relative (x, y), as
   * relative points: one at a display scale of 1, two or three at 2.5.
   */
  devicePointsIn(x, y) {
    const scale = this._win.devicePixelRatio;
    const axis = (v, origin, size) => {
      // The content area starts on the device pixel nearest its CSS origin.
      const start = Math.round(origin * scale);
      // At a fractional scale the content's far edge falls inside its last CSS
      // pixel, and a device pixel past it is chrome: a move there is never
      // acked and the page sees nothing. Measured 2026-12-01, Windows identity
      // at 1.25: up to 12 of 12 moves to the bottom row dropped. Such points
      // take the last device pixel wholly inside the content.
      const last = Math.floor((origin + size) * scale) - start - 1;
      const points = new Set();
      for (let k = Math.ceil(Math.floor(v) * scale); k < (Math.floor(v) + 1) * scale; k++)
        points.add(Math.min(k, last));
      return [...points].map(k => (start + k) / scale - origin);
    };
    const xs = axis(x, this._box.left, this._box.width);
    return axis(y, this._box.top, this._box.height).flatMap(py => xs.map(px => ({x: px, y: py})));
  }

  /** Relative point -> absolute, snapped clear of both of the element's edges. */
  toAbsolute(x, y) {
    return {
      x: Math.min(Math.max(x + this._box.left, this._originX), this._limitX),
      y: Math.min(Math.max(y + this._box.top, this._originY), this._limitY),
    };
  }

  _sendAbsolute(eventType, absX, absY) {
    return this._win.windowUtils.jugglerSendMouseEvent(
      eventType,
      absX,
      absY,
      this._args.button,
      this._args.clickCount,
      this._args.modifiers,
      false /* aIgnoreRootScrollFrame */,
      0.0 /* pressure */,
      // MOZ_SOURCE_MOUSE: a real mouse reports PointerEvent.pointerType "mouse";
      // MOZ_SOURCE_UNKNOWN (0) surfaces as an empty pointerType, which no OS
      // input path ever produces (daijro/camoucat#776, microsoft/playwright#38376).
      this._win.MouseEvent.MOZ_SOURCE_MOUSE /* inputSource */,
      true /* isDOMEventSynthesized */,
      false /* isWidgetEventSynthesized */,
      this._args.buttons,
      this._win.windowUtils.DEFAULT_MOUSE_POINTER_ID /* pointerIdentifier */,
      false /* disablePointerEvent */
    );
  }

  /**
   * The open chrome popup over an absolute point, if there is one.
   *
   * The parent hands a mouse event at a point inside a visible popup (the date
   * picker, a permission doorhanger) to that popup, not to the browser under
   * it (PresShell::EventHandler::ComputeRootFrameToHandleEventWithPopup), as
   * an OS click there lands on the popup. The renderer never sees it, so there
   * is no ack to wait for. Waiting cost 5s per event (kAckDeadlineMs): a
   * click under the picker showPicker() opened took 15s and timed out
   * Playwright, where stock's click went to the picker at once (2026-11-03,
   * tests/playwright/patches/popup-covered-click.py). Mirrors
   * nsXULPopupManager::GetVisiblePopups: visible, and not transparent to the mouse.
   *
   * The parent counts a popup from ePopupVisible, which layout sets on an
   * opening popup that state still reports as "showing". Flushing layout first
   * makes every popup with an outer rect (empty until it opens) one the parent
   * hands the event to, so this neither waits out the deadline for a click the
   * popup took nor skips the ack of a move the page still gets.
   */
  _popupAt(absX, absY) {
    const popups = [...this._win.document.querySelectorAll('panel, menupopup, tooltip')]
        .filter(popup => popup.state === 'open' || popup.state === 'showing');
    if (popups.some(popup => popup.state === 'showing'))
      this._win.windowUtils.flushLayoutWithoutThrottledAnimations();
    let point = null;
    for (const popup of popups) {
      if (this._win.getComputedStyle(popup).pointerEvents === 'none')
        continue;
      const r = popup.getOuterScreenRect();
      if (!r.width || !r.height)
        continue;
      point ??= this._win.windowUtils.toScreenRectInCSSUnits(absX, absY, 0, 0);
      if (point.x >= r.left && point.x < r.right && point.y >= r.top && point.y < r.bottom)
        return popup;
    }
    return null;
  }

  /**
   * Dispatch one event and wait for the renderer to ack it, under a deadline.
   *
   * Returns the ack event object, or null if none arrived in time -- in which
   * case the event is dropped and a warning is logged -- or {taken} at once
   * when an open popup over the point (_popupAt) or the compositor took the
   * event. Never rejects and never
   * waits forever: input dispatch is serialized on activateAndRun()'s
   * process-global chain, so an unbounded wait here wedges every later input
   * event in the process, in every tab, for the life of the browser.
   */
  async sendAcked(watcher, eventType, x, y, deadlineMs = kAckDeadlineMs) {
    this._remeasure();
    const {x: absX, y: absY} = this.toAbsolute(x, y);
    const popup = this._popupAt(absX, absY);
    // This dispatches to the renderer synchronously.
    const jugglerEventId = this._sendAbsolute(eventType, absX, absY);
    // Id 0: the compositor kept the event, dragging a scrollbar with it.
    if (popup || !jugglerEventId)
      return {jugglerEventId, taken: true};
    // A move reaches the page at the next refresh tick; the renderer acks it
    // on arrival as "mousequeued" (BrowserChild::RecvRealMouseMoveEvent).
    const arrival = eventType === 'mousemove' ? 'mousequeued' : eventType;
    const ack = await watcher.ensureEventWithin(
      arrival, deadlineMs, eventObject => eventObject.jugglerEventId === jugglerEventId);
    if (!ack)
      warnUndelivered(eventType, x, y, this._box, deadlineMs);
    return ack;
  }

  /**
   * Dispatch a move and wait until the renderer has queued it. The page gets
   * it at the next refresh tick, coalesced with the moves queued since the
   * last one; the returned handle's delivered() waits for that, under the
   * same deadline (deliveryWatcher must listen for 'mousemove' from before
   * the dispatch). Returns null when the move was not queued in time.
   */
  async sendQueuedMove(watcher, deliveryWatcher, x, y) {
    const queued = await this.sendAcked(watcher, 'mousemove', x, y);
    // A move something else took never reaches the page either.
    if (!queued || queued.taken) {
      deliveryWatcher.dispose();
      return null;
    }
    return {
      // A newer move disposes this watcher: that move is then the one to wait for.
      delivered: async () => {
        const ack = await deliveryWatcher.ensureEventWithin(
          'mousemove', kAckDeadlineMs, eventObject => eventObject.jugglerEventId === queued.jugglerEventId)
          .catch(() => true);
        if (!ack)
          dump(`[juggler] WARN a queued mousemove at (${x}, ${y}) had not reached the page after ${kAckDeadlineMs}ms; going on\n`);
        return ack;
      },
      dispose: () => deliveryWatcher.dispose(),
    };
  }

  /**
   * Dispatch a planned humanized move (input/CursorTrajectory.js): every step
   * but the last is an intermediate point, and the last is the destination,
   * always dispatched.
   *
   * The steps keep the timing that was planned, because Cursory replays
   * timing recorded from a real hand: the gaps are uneven, and evening them out
   * would throw away the half of the realism that is not the shape of the path.
   * `play` (input/Pacer.js) holds each step to its own due time from the
   * start of the move, not a gap after the previous ack, so a late ack delays
   * only its own point; a skipped point shifts nothing that follows it.
   *
   * Each step measures the browser rect afresh (_remeasure). A curve leaves the
   * viewport more often than it sounds: measured over 400 random moves, 69% of
   * Cursory paths stray outside the box spanned by their own endpoints, by up
   * to 184px, and 15 of 40 mousecrack entry moves climbed above the page
   * first, by up to 274px. A real pointer that leaves the page fires mouseout/mouseleave and
   * comes back with mouseover, so a curve heading out of the viewport leaves
   * it where and when it crosses the edge (_crossing); one that lands in a
   * band of it the window does not show moves the pointer off the content
   * there (leaveContent). The next point inside re-enters it.
   *
   * Bounding each ack individually is not enough to bound the work: a curve is
   * dispatched inside a SINGLE activation-chain slot, and holds up to ~90
   * points at the 1.5s default ceiling at 60Hz, ~190 at the 125Hz the generator
   * now holds (measured worst case over 800 moves at 60Hz was 83). A curve
   * riding a coordinate that cannot be delivered would spend that many times
   * the deadline there. So the first undelivered point abandons the rest of the
   * curve and the move goes straight to its destination. Intermediate points
   * are humanization garnish: if one did not reach the renderer the rest of
   * that curve almost certainly will not either, and dropping them costs
   * realism, not correctness. Pacing also fast-forwards to the destination once
   * a move runs past 1.5x its time budget.
   *
   * @param {{x: number, y: number}} from where the cursor is, which the plan
   *     leaves out: NaN when it is not known (parkOffContent)
   * @param {{steps: Array<{x: number, y: number, t: number}>}} plan
   * @param {(plan: object, dispatchStep: Function) => Promise} play
   * @param {(x: number, y: number) => Promise} [sendDestination] how the last
   *     step goes out; PageHandler's _sendMove, so the next command waits until
   *     the page has it, as after an unplanned move.
   */
  async sendTrajectoryAcked(watcher, eventType, from, plan, play,
                            sendDestination = (x, y) => this.sendAcked(watcher, eventType, x, y)) {
    // A point on the pixel the cursor is already on generates no eMouseMove, so
    // it is never acked and the wait below would burn the whole deadline. The
    // generator already drops those, but it cannot see which points this method
    // skipped for being off-screen, and skipping one can leave the next landing
    // back where the last dispatch left the cursor. Tracking what was actually
    // dispatched is the only place that check is reliable.
    // The cursor's own position goes first, so that a curve heading straight
    // off the page leaves from it (below). It is never sent: the cursor is
    // already on that pixel.
    this._remeasure();
    const start = this.isInViewport(from.x, from.y) && this._isShown(from.x, from.y);
    const steps = start ? [{x: from.x, y: from.y, t: 0}, ...plan.steps] : plan.steps;
    let lastX = start ? Math.round(from.x) : NaN;
    let lastY = start ? Math.round(from.y) : NaN;
    let offContent = false;
    // An intermediate step goes out at its due time without waiting for the
    // renderer's ack: at a 125 Hz mouse's 8 ms a step's ack under load took
    // longer than the gap, so awaiting each one made every later step late
    // (a 500 ms plan took 750). The dispatch itself is synchronous and in
    // order; only the ack is outstanding, each under its own deadline. A
    // failed ack abandons the curve at the next step, and the destination
    // waits for every outstanding one, so the page has them all first.
    let failed = false;
    const outstanding = [];
    const destination = steps.length - 1;
    const send = async (x, y) => {
      if (Math.round(x) === lastX && Math.round(y) === lastY)
        return true;
      // sendAcked dispatches before its first await.
      outstanding.push(this.sendAcked(watcher, eventType, x, y).then(ack => {
        if (!ack)
          failed = true;
      }));
      lastX = Math.round(x);
      lastY = Math.round(y);
      return true;
    };
    // An exit waits for the moves before it. Unacked, the last one inside was
    // still queued for the next refresh when the exit went out, so the page
    // never saw it: its last mousemove came a whole step before the mouseout,
    // 40ms in one run, where stock's are within a millisecond.
    const leave = async (x, y) => {
      await Promise.all(outstanding);
      this.leaveContent(x, y);
      offContent = true;
      lastX = NaN;
      lastY = NaN;
    };
    await play({...plan, steps}, async (step, i) => {
      const {x, y} = step;
      if (i === destination) {
        // A move asked to end outside the viewport has crossed its edge on the
        // way (below); its destination is off the content too.
        if (!this.isInViewport(x, y)) {
          if (!offContent)
            await leave(x, y);
          return true;
        }
        await Promise.all(outstanding);
        await this._reveal(x, y);
        await sendDestination(x, y);
        return true;
      }
      if (failed)
        return false;
      const begun = ChromeUtils.now();
      this._remeasure();
      if (!this.isInViewport(x, y) || !this._isShown(x, y)) {
        if (!offContent)
          await leave(x, y);
        return true;
      }
      offContent = false;
      if (!await send(x, y))
        return false;
      // A step on the way to one outside the viewport leaves it at the moment
      // the pointer crosses the edge, not at the next step's time.
      const next = steps[i + 1];
      if (this.isInViewport(next.x, next.y))
        return true;
      const {ms, last, exit} = this._crossing(step, next);
      const wait = ms - (ChromeUtils.now() - begun);
      if (wait > 0)
        await new Promise(resolve => setTimeout(resolve, wait));
      if (last && !await send(last.x, last.y))
        return false;
      await leave(exit.x, exit.y);
      return true;
    });
  }

  /**
   * Take the pointer off the content toward a relative point outside the
   * viewport, as a curve straying off the page does. Above the content,
   * within its width, is the toolbar, where a cursor leaving through the top
   * edge really is, so the pointer moves there. The content reaches the
   * window's other edges, so a pointer leaving through them leaves the window
   * (leaveWindow). Unacked: the renderer sees only the exit. The next point
   * inside the content re-enters it with mouseover.
   */
  leaveContent(x, y) {
    // The last row wholly above the content: the row the content's fractional
    // top falls in is partly content (see _measured).
    const absY = Math.floor(this._box.top + y);
    if (y < 0 && absY >= 0 && absY < Math.floor(this._box.top)) {
      const absX = Math.min(Math.max(x, 0), this._box.width - 1) + this._box.left;
      this._sendAbsolute('mousemove', absX, absY);
      return;
    }
    this.leaveWindow(x, y);
  }

  /**
   * How a pointer moving from the step `from`, inside the viewport, to the
   * step `to`, outside it, leaves: `ms` after `from` it crosses the edge,
   * having last been seen at `last` (null if not since `from`), and leaves
   * for `exit`. Stock 159.0 on X11 (27 exits by hand, slow and fast, every
   * edge) fires one more mousemove 0-5px inside the edge, then the mouseout
   * 1-8px past it within a millisecond, 2-8px apart and further apart the
   * faster the pointer: the last sample of a mouse polled every millisecond,
   * and the first one after. They were never less than 2px apart.
   */
  _crossing(from, to) {
    const {width, height} = this._box;
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    // How far along from->to each coordinate reaches its edge of the content.
    const reach = (f, d, size) => d < 0 && f + d < 0 ? -f / d : d > 0 && f + d >= size ? (size - f) / d : Infinity;
    const k = Math.min(reach(from.x, dx, width), reach(from.y, dy, height));
    const at = u => ({x: from.x + u * dx, y: from.y + u * dy});
    // A step's planned time is rounded to whole ms (toSteps), so one can carry
    // 16px in 0 ms. No pointer stock measured moved faster than 15 px/ms
    // (14.9px between the last move and the exit), so a step is taken to last
    // at least as long as that pointer would need, with room for rounding both
    // points.
    const span = Math.max(to.t - from.t, 1, Math.hypot(dx, dy) / kMaxPointerPxPerMs);
    const ms = k * span;
    const sampled = Math.floor(ms);
    const clamp = (v, size) => Math.min(Math.max(Math.round(v), 0), size - 1);
    const sample = sampled > 0 ? at(sampled / span) : null;
    const last = sample && {x: clamp(sample.x, width), y: clamp(sample.y, height)};
    const seen = last ?? {x: Math.round(from.x), y: Math.round(from.y)};
    const exit = at(Math.max((sampled + 1) / span, (Math.hypot(seen.x - from.x, seen.y - from.y) + 2) / Math.hypot(dx, dy)));
    // The coordinate that crossed lands on a pixel past its edge, and on one
    // further out if the pixels the page sees would be under 2px apart.
    const crossedX = reach(from.x, dx, width) === k;
    const beyond = (v, d, size) => d < 0 ? Math.min(Math.floor(v), -1) : Math.max(Math.floor(v), size);
    let x = crossedX ? beyond(exit.x, dx, width) : Math.round(exit.x);
    let y = crossedX ? Math.round(exit.y) : beyond(exit.y, dy, height);
    if (Math.hypot(x - seen.x, y - seen.y) < 2) {
      if (crossedX)
        x += Math.sign(dx);
      else
        y += Math.sign(dy);
    }
    return {ms, last, exit: {x, y}};
  }

  /**
   * Move the pointer off the content to the relative point (x, y), outside the
   * viewport or in a band of it the window does not show. That point is on the
   * chrome when the window has some there (the toolbar above the content), so
   * the pointer moves onto it; past the window's own edge the pointer leaves
   * the window. Unacked: neither event reaches the renderer, which sees only
   * the exit.
   */
  leaveContent(x, y) {
    // The row the content's fractional top falls in is partly content (see the
    // constructor), so a point above the content is floored onto the row above.
    const absX = Math.floor(this._box.left + x);
    const absY = Math.floor(this._box.top + y);
    const onChrome = absX >= 0 && absY >= 0 && absX < this._win.innerWidth && absY < this._win.innerHeight;
    this._sendAbsolute(onChrome ? 'mousemove' : 'mousecancel', absX, absY);
  }

  /**
   * The pointer leaves the window, or comes back to it at a relative point, as
   * when a GTK drag session takes the pointer and gives it back. A widget exit
   * and enter, sent to the chrome window so the parent's hover state leaves as
   * well as the page's. Unacked: neither is a mouse event the renderer acks.
   */
  leaveWindow(x, y) {
    const {x: absX, y: absY} = this.toAbsolute(x, y);
    this._sendAbsolute('mousecancel', absX, absY);
  }

  enterWindow(x, y) {
    const {x: absX, y: absY} = this.toAbsolute(x, y);
    this._sendAbsolute('mouseover', absX, absY);
  }

  /**
   * Hover a relative point without moving there: a widget-synthesized
   * mousemove, as the presshell sends when what is under the pointer changes.
   * It fires the over/out and enter/leave chains but no mousemove. Unacked.
   */
  synthesizeHover(x, y) {
    const {x: absX, y: absY} = this.toAbsolute(x, y);
    return this._win.windowUtils.jugglerSendMouseEvent(
      'mousemove', absX, absY, this._args.button, 0, this._args.modifiers,
      false /* aIgnoreRootScrollFrame */, 0.0 /* pressure */,
      this._win.MouseEvent.MOZ_SOURCE_MOUSE /* inputSource */,
      true /* isDOMEventSynthesized */, true /* isWidgetEventSynthesized */,
      this._args.buttons, this._win.windowUtils.DEFAULT_MOUSE_POINTER_ID, false);
  }

  /** Wheel events take the same conversion; they are not acked. */
  sendWheel(x, y, {deltaX, deltaY, deltaZ, deltaMode, lineOrPageDeltaX, lineOrPageDeltaY, nativeNotches = false}) {
    const {x: absX, y: absY} = this.toAbsolute(x, y);
    const utils = this._win.windowUtils;
    // The widget reads pixel deltas as device pixels. Scale by the chrome
    // window's real ratio, not this._win.devicePixelRatio (MaskConfig spoofs it).
    const scale = deltaMode === 0 /* WheelEvent.DOM_DELTA_PIXEL */
        ? utils.toTopLevelWidgetRect(0, 0, 1, 1).width
        : 1;
    utils.sendWheelEvent(
      absX,
      absY,
      deltaX * scale,
      deltaY * scale,
      deltaZ * scale,
      deltaMode,
      this._args.modifiers,
      lineOrPageDeltaX,
      lineOrPageDeltaY,
      nativeNotches ? utils.WHEEL_EVENT_NATIVE_NOTCHES : 0);
  }
}
