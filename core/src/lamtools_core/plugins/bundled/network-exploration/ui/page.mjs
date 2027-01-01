import { bytes as e, networkStore as t } from "./store.mjs";
//#region node_modules/@vue/shared/dist/shared.esm-bundler.js
// @__NO_SIDE_EFFECTS__
function n(e) {
	let t = /* @__PURE__ */ Object.create(null);
	for (let n of e.split(",")) t[n] = 1;
	return (e) => e in t;
}
var r = {}, i = [], a = () => {}, o = () => !1, s = (e) => e.charCodeAt(0) === 111 && e.charCodeAt(1) === 110 && (e.charCodeAt(2) > 122 || e.charCodeAt(2) < 97), c = (e) => e.startsWith("onUpdate:"), l = Object.assign, u = (e, t) => {
	let n = e.indexOf(t);
	n > -1 && e.splice(n, 1);
}, d = Object.prototype.hasOwnProperty, f = (e, t) => d.call(e, t), p = Array.isArray, m = (e) => C(e) === "[object Map]", h = (e) => C(e) === "[object Set]", g = (e) => C(e) === "[object Date]", _ = (e) => typeof e == "function", v = (e) => typeof e == "string", y = (e) => typeof e == "symbol", b = (e) => typeof e == "object" && !!e, x = (e) => (b(e) || _(e)) && _(e.then) && _(e.catch), S = Object.prototype.toString, C = (e) => S.call(e), w = (e) => C(e).slice(8, -1), T = (e) => C(e) === "[object Object]", E = (e) => v(e) && e !== "NaN" && e[0] !== "-" && "" + parseInt(e, 10) === e, D = /* @__PURE__ */ n(",key,ref,ref_for,ref_key,onVnodeBeforeMount,onVnodeMounted,onVnodeBeforeUpdate,onVnodeUpdated,onVnodeBeforeUnmount,onVnodeUnmounted"), O = (e) => {
	let t = /* @__PURE__ */ Object.create(null);
	return ((n) => t[n] || (t[n] = e(n)));
}, ee = /-\w/g, k = O((e) => e.replace(ee, (e) => e.slice(1).toUpperCase())), A = /\B([A-Z])/g, j = O((e) => e.replace(A, "-$1").toLowerCase()), M = O((e) => e.charAt(0).toUpperCase() + e.slice(1)), te = O((e) => e ? `on${M(e)}` : ""), N = (e, t) => !Object.is(e, t), ne = (e, ...t) => {
	for (let n = 0; n < e.length; n++) e[n](...t);
}, re = (e, t, n, r = !1) => {
	Object.defineProperty(e, t, {
		configurable: !0,
		enumerable: !1,
		writable: r,
		value: n
	});
}, ie = (e) => {
	let t = parseFloat(e);
	return isNaN(t) ? e : t;
}, ae = (e) => {
	let t = v(e) ? Number(e) : NaN;
	return isNaN(t) ? e : t;
}, oe, se = () => oe ||= typeof globalThis < "u" ? globalThis : typeof self < "u" ? self : typeof window < "u" ? window : typeof global < "u" ? global : {};
function ce(e) {
	if (p(e)) {
		let t = {};
		for (let n = 0; n < e.length; n++) {
			let r = e[n], i = v(r) ? fe(r) : ce(r);
			if (i) for (let e in i) t[e] = i[e];
		}
		return t;
	} else if (v(e) || b(e)) return e;
}
var le = /;(?![^(]*\))/g, ue = /:([^]+)/, de = /\/\*[^]*?\*\//g;
function fe(e) {
	let t = {};
	return e.replace(de, "").split(le).forEach((e) => {
		if (e) {
			let n = e.split(ue);
			n.length > 1 && (t[n[0].trim()] = n[1].trim());
		}
	}), t;
}
function P(e) {
	let t = "";
	if (v(e)) t = e;
	else if (p(e)) for (let n = 0; n < e.length; n++) {
		let r = P(e[n]);
		r && (t += r + " ");
	}
	else if (b(e)) for (let n in e) e[n] && (t += n + " ");
	return t.trim();
}
var pe = "itemscope,allowfullscreen,formnovalidate,ismap,nomodule,novalidate,readonly", me = /* @__PURE__ */ n(pe);
pe + "";
function he(e) {
	return !!e || e === "";
}
function ge(e, t) {
	if (e.length !== t.length) return !1;
	let n = !0;
	for (let r = 0; n && r < e.length; r++) n = _e(e[r], t[r]);
	return n;
}
function _e(e, t) {
	if (e === t) return !0;
	let n = g(e), r = g(t);
	if (n || r) return n && r ? e.getTime() === t.getTime() : !1;
	if (n = y(e), r = y(t), n || r) return e === t;
	if (n = p(e), r = p(t), n || r) return n && r ? ge(e, t) : !1;
	if (n = b(e), r = b(t), n || r) {
		if (!n || !r || Object.keys(e).length !== Object.keys(t).length) return !1;
		for (let n in e) {
			let r = e.hasOwnProperty(n), i = t.hasOwnProperty(n);
			if (r && !i || !r && i || !_e(e[n], t[n])) return !1;
		}
	}
	return String(e) === String(t);
}
function ve(e, t) {
	return e.findIndex((e) => _e(e, t));
}
var ye = (e) => !!(e && e.__v_isRef === !0), F = (e) => v(e) ? e : e == null ? "" : p(e) || b(e) && (e.toString === S || !_(e.toString)) ? ye(e) ? F(e.value) : JSON.stringify(e, be, 2) : String(e), be = (e, t) => ye(t) ? be(e, t.value) : m(t) ? { [`Map(${t.size})`]: [...t.entries()].reduce((e, [t, n], r) => (e[xe(t, r) + " =>"] = n, e), {}) } : h(t) ? { [`Set(${t.size})`]: [...t.values()].map((e) => xe(e)) } : y(t) ? xe(t) : b(t) && !p(t) && !T(t) ? String(t) : t, xe = (e, t = "") => y(e) ? `Symbol(${e.description ?? t})` : e, Se, Ce = class {
	constructor(e = !1) {
		this.detached = e, this._active = !0, this._on = 0, this.effects = [], this.cleanups = [], this._isPaused = !1, this._warnOnRun = !0, this.__v_skip = !0, !e && Se && (Se.active ? (this.parent = Se, this.index = (Se.scopes ||= []).push(this) - 1) : (this._active = !1, this._warnOnRun = !1));
	}
	get active() {
		return this._active;
	}
	pause() {
		if (this._active) {
			this._isPaused = !0;
			let e, t;
			if (this.scopes) for (e = 0, t = this.scopes.length; e < t; e++) this.scopes[e].pause();
			for (e = 0, t = this.effects.length; e < t; e++) this.effects[e].pause();
		}
	}
	resume() {
		if (this._active && this._isPaused) {
			this._isPaused = !1;
			let e, t;
			if (this.scopes) for (e = 0, t = this.scopes.length; e < t; e++) this.scopes[e].resume();
			for (e = 0, t = this.effects.length; e < t; e++) this.effects[e].resume();
		}
	}
	run(e) {
		if (this._active) {
			let t = Se;
			try {
				return Se = this, e();
			} finally {
				Se = t;
			}
		}
	}
	on() {
		++this._on === 1 && (this.prevScope = Se, Se = this);
	}
	off() {
		if (this._on > 0 && --this._on === 0) {
			if (Se === this) Se = this.prevScope;
			else {
				let e = Se;
				for (; e;) {
					if (e.prevScope === this) {
						e.prevScope = this.prevScope;
						break;
					}
					e = e.prevScope;
				}
			}
			this.prevScope = void 0;
		}
	}
	stop(e) {
		if (this._active) {
			this._active = !1;
			let t, n;
			for (t = 0, n = this.effects.length; t < n; t++) this.effects[t].stop();
			for (this.effects.length = 0, t = 0, n = this.cleanups.length; t < n; t++) this.cleanups[t]();
			if (this.cleanups.length = 0, this.scopes) {
				for (t = 0, n = this.scopes.length; t < n; t++) this.scopes[t].stop(!0);
				this.scopes.length = 0;
			}
			if (!this.detached && this.parent && !e) {
				let e = this.parent.scopes.pop();
				e && e !== this && (this.parent.scopes[this.index] = e, e.index = this.index);
			}
			this.parent = void 0;
		}
	}
};
function we() {
	return Se;
}
var I, Te = /* @__PURE__ */ new WeakSet(), Ee = class {
	constructor(e) {
		this.fn = e, this.deps = void 0, this.depsTail = void 0, this.flags = 5, this.next = void 0, this.cleanup = void 0, this.scheduler = void 0, Se && (Se.active ? Se.effects.push(this) : this.flags &= -2);
	}
	pause() {
		this.flags |= 64;
	}
	resume() {
		this.flags & 64 && (this.flags &= -65, Te.has(this) && (Te.delete(this), this.trigger()));
	}
	notify() {
		this.flags & 2 && !(this.flags & 32) || this.flags & 8 || Ae(this);
	}
	run() {
		if (!(this.flags & 1)) return this.fn();
		this.flags |= 2, Ue(this), Ne(this);
		let e = I, t = ze;
		I = this, ze = !0;
		try {
			return this.fn();
		} finally {
			Pe(this), I = e, ze = t, this.flags &= -3;
		}
	}
	stop() {
		if (this.flags & 1) {
			for (let e = this.deps; e; e = e.nextDep) Le(e);
			this.deps = this.depsTail = void 0, Ue(this), this.onStop && this.onStop(), this.flags &= -2;
		}
	}
	trigger() {
		this.flags & 64 ? Te.add(this) : this.scheduler ? this.scheduler() : this.runIfDirty();
	}
	runIfDirty() {
		Fe(this) && this.run();
	}
	get dirty() {
		return Fe(this);
	}
}, De = 0, Oe, ke;
function Ae(e, t = !1) {
	if (e.flags |= 8, t) {
		e.next = ke, ke = e;
		return;
	}
	e.next = Oe, Oe = e;
}
function je() {
	De++;
}
function Me() {
	if (--De > 0) return;
	if (ke) {
		let e = ke;
		for (ke = void 0; e;) {
			let t = e.next;
			e.next = void 0, e.flags &= -9, e = t;
		}
	}
	let e;
	for (; Oe;) {
		let t = Oe;
		for (Oe = void 0; t;) {
			let n = t.next;
			if (t.next = void 0, t.flags &= -9, t.flags & 1) try {
				t.trigger();
			} catch (t) {
				e ||= t;
			}
			t = n;
		}
	}
	if (e) throw e;
}
function Ne(e) {
	for (let t = e.deps; t; t = t.nextDep) t.version = -1, t.prevActiveLink = t.dep.activeLink, t.dep.activeLink = t;
}
function Pe(e) {
	let t, n = e.depsTail, r = n;
	for (; r;) {
		let e = r.prevDep;
		r.version === -1 ? (r === n && (n = e), Le(r), Re(r)) : t = r, r.dep.activeLink = r.prevActiveLink, r.prevActiveLink = void 0, r = e;
	}
	e.deps = t, e.depsTail = n;
}
function Fe(e) {
	for (let t = e.deps; t; t = t.nextDep) if (t.dep.version !== t.version || t.dep.computed && (Ie(t.dep.computed) || t.dep.version !== t.version)) return !0;
	return !!e._dirty;
}
function Ie(e) {
	if (e.flags & 4 && !(e.flags & 16) || (e.flags &= -17, e.globalVersion === We) || (e.globalVersion = We, !e.isSSR && e.flags & 128 && (!e.deps && !e._dirty || !Fe(e)))) return;
	e.flags |= 2;
	let t = e.dep, n = I, r = ze;
	I = e, ze = !0;
	try {
		Ne(e);
		let n = e.fn(e._value);
		(t.version === 0 || N(n, e._value)) && (e.flags |= 128, e._value = n, t.version++);
	} catch (e) {
		throw t.version++, e;
	} finally {
		I = n, ze = r, Pe(e), e.flags &= -3;
	}
}
function Le(e, t = !1) {
	let { dep: n, prevSub: r, nextSub: i } = e;
	if (r && (r.nextSub = i, e.prevSub = void 0), i && (i.prevSub = r, e.nextSub = void 0), n.subs === e && (n.subs = r, !r && n.computed)) {
		n.computed.flags &= -5;
		for (let e = n.computed.deps; e; e = e.nextDep) Le(e, !0);
	}
	!t && !--n.sc && n.map && n.map.delete(n.key);
}
function Re(e) {
	let { prevDep: t, nextDep: n } = e;
	t && (t.nextDep = n, e.prevDep = void 0), n && (n.prevDep = t, e.nextDep = void 0);
}
var ze = !0, Be = [];
function Ve() {
	Be.push(ze), ze = !1;
}
function He() {
	let e = Be.pop();
	ze = e === void 0 ? !0 : e;
}
function Ue(e) {
	let { cleanup: t } = e;
	if (e.cleanup = void 0, t) {
		let e = I;
		I = void 0;
		try {
			t();
		} finally {
			I = e;
		}
	}
}
var We = 0, Ge = class {
	constructor(e, t) {
		this.sub = e, this.dep = t, this.version = t.version, this.nextDep = this.prevDep = this.nextSub = this.prevSub = this.prevActiveLink = void 0;
	}
}, Ke = class {
	constructor(e) {
		this.computed = e, this.version = 0, this.activeLink = void 0, this.subs = void 0, this.map = void 0, this.key = void 0, this.sc = 0, this.__v_skip = !0;
	}
	track(e) {
		if (!I || !ze || I === this.computed) return;
		let t = this.activeLink;
		if (t === void 0 || t.sub !== I) t = this.activeLink = new Ge(I, this), I.deps ? (t.prevDep = I.depsTail, I.depsTail.nextDep = t, I.depsTail = t) : I.deps = I.depsTail = t, qe(t);
		else if (t.version === -1 && (t.version = this.version, t.nextDep)) {
			let e = t.nextDep;
			e.prevDep = t.prevDep, t.prevDep && (t.prevDep.nextDep = e), t.prevDep = I.depsTail, t.nextDep = void 0, I.depsTail.nextDep = t, I.depsTail = t, I.deps === t && (I.deps = e);
		}
		return t;
	}
	trigger(e) {
		this.version++, We++, this.notify(e);
	}
	notify(e) {
		je();
		try {
			for (let e = this.subs; e; e = e.prevSub) e.sub.notify() && e.sub.dep.notify();
		} finally {
			Me();
		}
	}
};
function qe(e) {
	if (e.dep.sc++, e.sub.flags & 4) {
		let t = e.dep.computed;
		if (t && !e.dep.subs) {
			t.flags |= 20;
			for (let e = t.deps; e; e = e.nextDep) qe(e);
		}
		let n = e.dep.subs;
		n !== e && (e.prevSub = n, n && (n.nextSub = e)), e.dep.subs = e;
	}
}
var Je = /* @__PURE__ */ new WeakMap(), Ye = /* @__PURE__ */ Symbol(""), Xe = /* @__PURE__ */ Symbol(""), Ze = /* @__PURE__ */ Symbol("");
function Qe(e, t, n) {
	if (ze && I) {
		let t = Je.get(e);
		t || Je.set(e, t = /* @__PURE__ */ new Map());
		let r = t.get(n);
		r || (t.set(n, r = new Ke()), r.map = t, r.key = n), r.track();
	}
}
function $e(e, t, n, r, i, a) {
	let o = Je.get(e);
	if (!o) {
		We++;
		return;
	}
	let s = (e) => {
		e && e.trigger();
	};
	if (je(), t === "clear") o.forEach(s);
	else {
		let i = p(e), a = i && E(n);
		if (i && n === "length") {
			let e = Number(r);
			o.forEach((t, n) => {
				(n === "length" || n === Ze || !y(n) && n >= e) && s(t);
			});
		} else switch ((n !== void 0 || o.has(void 0)) && s(o.get(n)), a && s(o.get(Ze)), t) {
			case "add":
				i ? a && s(o.get("length")) : (s(o.get(Ye)), m(e) && s(o.get(Xe)));
				break;
			case "delete":
				i || (s(o.get(Ye)), m(e) && s(o.get(Xe)));
				break;
			case "set":
				m(e) && s(o.get(Ye));
				break;
		}
	}
	Me();
}
function et(e) {
	let t = /* @__PURE__ */ L(e);
	return t === e ? t : (Qe(t, "iterate", Ze), /* @__PURE__ */ zt(e) ? t : t.map(Ht));
}
function tt(e) {
	return Qe(e = /* @__PURE__ */ L(e), "iterate", Ze), e;
}
function nt(e, t) {
	return /* @__PURE__ */ Rt(e) ? Ut(/* @__PURE__ */ Lt(e) ? Ht(t) : t) : Ht(t);
}
var rt = {
	__proto__: null,
	[Symbol.iterator]() {
		return it(this, Symbol.iterator, (e) => nt(this, e));
	},
	concat(...e) {
		return et(this).concat(...e.map((e) => p(e) ? et(e) : e));
	},
	entries() {
		return it(this, "entries", (e) => (e[1] = nt(this, e[1]), e));
	},
	every(e, t) {
		return ot(this, "every", e, t, void 0, arguments);
	},
	filter(e, t) {
		return ot(this, "filter", e, t, (e) => e.map((e) => nt(this, e)), arguments);
	},
	find(e, t) {
		return ot(this, "find", e, t, (e) => nt(this, e), arguments);
	},
	findIndex(e, t) {
		return ot(this, "findIndex", e, t, void 0, arguments);
	},
	findLast(e, t) {
		return ot(this, "findLast", e, t, (e) => nt(this, e), arguments);
	},
	findLastIndex(e, t) {
		return ot(this, "findLastIndex", e, t, void 0, arguments);
	},
	forEach(e, t) {
		return ot(this, "forEach", e, t, void 0, arguments);
	},
	includes(...e) {
		return ct(this, "includes", e);
	},
	indexOf(...e) {
		return ct(this, "indexOf", e);
	},
	join(e) {
		return et(this).join(e);
	},
	lastIndexOf(...e) {
		return ct(this, "lastIndexOf", e);
	},
	map(e, t) {
		return ot(this, "map", e, t, void 0, arguments);
	},
	pop() {
		return lt(this, "pop");
	},
	push(...e) {
		return lt(this, "push", e);
	},
	reduce(e, ...t) {
		return st(this, "reduce", e, t);
	},
	reduceRight(e, ...t) {
		return st(this, "reduceRight", e, t);
	},
	shift() {
		return lt(this, "shift");
	},
	some(e, t) {
		return ot(this, "some", e, t, void 0, arguments);
	},
	splice(...e) {
		return lt(this, "splice", e);
	},
	toReversed() {
		return et(this).toReversed();
	},
	toSorted(e) {
		return et(this).toSorted(e);
	},
	toSpliced(...e) {
		return et(this).toSpliced(...e);
	},
	unshift(...e) {
		return lt(this, "unshift", e);
	},
	values() {
		return it(this, "values", (e) => nt(this, e));
	}
};
function it(e, t, n) {
	let r = tt(e), i = r[t]();
	return r !== e && !/* @__PURE__ */ zt(e) && (i._next = i.next, i.next = () => {
		let e = i._next();
		return e.done || (e.value = n(e.value)), e;
	}), i;
}
var at = Array.prototype;
function ot(e, t, n, r, i, a) {
	let o = tt(e), s = o !== e && !/* @__PURE__ */ zt(e), c = o[t];
	if (c !== at[t]) {
		let t = c.apply(e, a);
		return s ? Ht(t) : t;
	}
	let l = n;
	o !== e && (s ? l = function(t, r) {
		return n.call(this, nt(e, t), r, e);
	} : n.length > 2 && (l = function(t, r) {
		return n.call(this, t, r, e);
	}));
	let u = c.call(o, l, r);
	return s && i ? i(u) : u;
}
function st(e, t, n, r) {
	let i = tt(e), a = i !== e && !/* @__PURE__ */ zt(e), o = n, s = !1;
	i !== e && (a ? (s = r.length === 0, o = function(t, r, i) {
		return s && (s = !1, t = nt(e, t)), n.call(this, t, nt(e, r), i, e);
	}) : n.length > 3 && (o = function(t, r, i) {
		return n.call(this, t, r, i, e);
	}));
	let c = i[t](o, ...r);
	return s ? nt(e, c) : c;
}
function ct(e, t, n) {
	let r = /* @__PURE__ */ L(e);
	Qe(r, "iterate", Ze);
	let i = r[t](...n);
	return (i === -1 || i === !1) && /* @__PURE__ */ Bt(n[0]) ? (n[0] = /* @__PURE__ */ L(n[0]), r[t](...n)) : i;
}
function lt(e, t, n = []) {
	Ve(), je();
	let r = (/* @__PURE__ */ L(e))[t].apply(e, n);
	return Me(), He(), r;
}
var ut = /* @__PURE__ */ n("__proto__,__v_isRef,__isVue"), dt = new Set(/* @__PURE__ */ Object.getOwnPropertyNames(Symbol).filter((e) => e !== "arguments" && e !== "caller").map((e) => Symbol[e]).filter(y));
function ft(e) {
	y(e) || (e = String(e));
	let t = /* @__PURE__ */ L(this);
	return Qe(t, "has", e), t.hasOwnProperty(e);
}
var pt = class {
	constructor(e = !1, t = !1) {
		this._isReadonly = e, this._isShallow = t;
	}
	get(e, t, n) {
		if (t === "__v_skip") return e.__v_skip;
		let r = this._isReadonly, i = this._isShallow;
		if (t === "__v_isReactive") return !r;
		if (t === "__v_isReadonly") return r;
		if (t === "__v_isShallow") return i;
		if (t === "__v_raw") return n === (r ? i ? jt : At : i ? kt : Ot).get(e) || Object.getPrototypeOf(e) === Object.getPrototypeOf(n) ? e : void 0;
		let a = p(e);
		if (!r) {
			let e;
			if (a && (e = rt[t])) return e;
			if (t === "hasOwnProperty") return ft;
		}
		let o = Reflect.get(e, t, /* @__PURE__ */ Wt(e) ? e : n);
		if ((y(t) ? dt.has(t) : ut(t)) || (r || Qe(e, "get", t), i)) return o;
		if (/* @__PURE__ */ Wt(o)) {
			let e = a && E(t) ? o : o.value;
			return r && b(e) ? /* @__PURE__ */ Ft(e) : e;
		}
		return b(o) ? r ? /* @__PURE__ */ Ft(o) : /* @__PURE__ */ Nt(o) : o;
	}
}, mt = class extends pt {
	constructor(e = !1) {
		super(!1, e);
	}
	set(e, t, n, r) {
		let i = e[t], a = p(e) && E(t);
		if (!this._isShallow) {
			let e = /* @__PURE__ */ Rt(i);
			if (!/* @__PURE__ */ zt(n) && !/* @__PURE__ */ Rt(n) && (i = /* @__PURE__ */ L(i), n = /* @__PURE__ */ L(n)), !a && /* @__PURE__ */ Wt(i) && !/* @__PURE__ */ Wt(n)) return e || (i.value = n), !0;
		}
		let o = a ? Number(t) < e.length : f(e, t), s = Reflect.set(e, t, n, /* @__PURE__ */ Wt(e) ? e : r);
		return e === /* @__PURE__ */ L(r) && (o ? N(n, i) && $e(e, "set", t, n, i) : $e(e, "add", t, n)), s;
	}
	deleteProperty(e, t) {
		let n = f(e, t), r = e[t], i = Reflect.deleteProperty(e, t);
		return i && n && $e(e, "delete", t, void 0, r), i;
	}
	has(e, t) {
		let n = Reflect.has(e, t);
		return (!y(t) || !dt.has(t)) && Qe(e, "has", t), n;
	}
	ownKeys(e) {
		return Qe(e, "iterate", p(e) ? "length" : Ye), Reflect.ownKeys(e);
	}
}, ht = class extends pt {
	constructor(e = !1) {
		super(!0, e);
	}
	set(e, t) {
		return !0;
	}
	deleteProperty(e, t) {
		return !0;
	}
}, gt = /* @__PURE__ */ new mt(), _t = /* @__PURE__ */ new ht(), vt = /* @__PURE__ */ new mt(!0), yt = (e) => e, bt = (e) => Reflect.getPrototypeOf(e);
function xt(e, t, n) {
	return function(...r) {
		let i = this.__v_raw, a = /* @__PURE__ */ L(i), o = m(a), s = e === "entries" || e === Symbol.iterator && o, c = e === "keys" && o, u = i[e](...r), d = n ? yt : t ? Ut : Ht;
		return !t && Qe(a, "iterate", c ? Xe : Ye), l(Object.create(u), { next() {
			let { value: e, done: t } = u.next();
			return t ? {
				value: e,
				done: t
			} : {
				value: s ? [d(e[0]), d(e[1])] : d(e),
				done: t
			};
		} });
	};
}
function St(e) {
	return function(...t) {
		return e === "delete" ? !1 : e === "clear" ? void 0 : this;
	};
}
function Ct(e, t) {
	let n = {
		get(n) {
			let r = this.__v_raw, i = /* @__PURE__ */ L(r), a = /* @__PURE__ */ L(n);
			e || (N(n, a) && Qe(i, "get", n), Qe(i, "get", a));
			let { has: o } = bt(i), s = t ? yt : e ? Ut : Ht;
			if (o.call(i, n)) return s(r.get(n));
			if (o.call(i, a)) return s(r.get(a));
			r !== i && r.get(n);
		},
		get size() {
			let t = this.__v_raw;
			return !e && Qe(/* @__PURE__ */ L(t), "iterate", Ye), t.size;
		},
		has(t) {
			let n = this.__v_raw, r = /* @__PURE__ */ L(n), i = /* @__PURE__ */ L(t);
			return e || (N(t, i) && Qe(r, "has", t), Qe(r, "has", i)), t === i ? n.has(t) : n.has(t) || n.has(i);
		},
		forEach(n, r) {
			let i = this, a = i.__v_raw, o = /* @__PURE__ */ L(a), s = t ? yt : e ? Ut : Ht;
			return !e && Qe(o, "iterate", Ye), a.forEach((e, t) => n.call(r, s(e), s(t), i));
		}
	};
	return l(n, e ? {
		add: St("add"),
		set: St("set"),
		delete: St("delete"),
		clear: St("clear")
	} : {
		add(e) {
			let n = /* @__PURE__ */ L(this), r = bt(n), i = /* @__PURE__ */ L(e), a = !t && !/* @__PURE__ */ zt(e) && !/* @__PURE__ */ Rt(e) ? i : e;
			return r.has.call(n, a) || N(e, a) && r.has.call(n, e) || N(i, a) && r.has.call(n, i) || (n.add(a), $e(n, "add", a, a)), this;
		},
		set(e, n) {
			!t && !/* @__PURE__ */ zt(n) && !/* @__PURE__ */ Rt(n) && (n = /* @__PURE__ */ L(n));
			let r = /* @__PURE__ */ L(this), { has: i, get: a } = bt(r), o = i.call(r, e);
			o ||= (e = /* @__PURE__ */ L(e), i.call(r, e));
			let s = a.call(r, e);
			return r.set(e, n), o ? N(n, s) && $e(r, "set", e, n, s) : $e(r, "add", e, n), this;
		},
		delete(e) {
			let t = /* @__PURE__ */ L(this), { has: n, get: r } = bt(t), i = n.call(t, e);
			i ||= (e = /* @__PURE__ */ L(e), n.call(t, e));
			let a = r ? r.call(t, e) : void 0, o = t.delete(e);
			return i && $e(t, "delete", e, void 0, a), o;
		},
		clear() {
			let e = /* @__PURE__ */ L(this), t = e.size !== 0, n = e.clear();
			return t && $e(e, "clear", void 0, void 0, void 0), n;
		}
	}), [
		"keys",
		"values",
		"entries",
		Symbol.iterator
	].forEach((r) => {
		n[r] = xt(r, e, t);
	}), n;
}
function wt(e, t) {
	let n = Ct(e, t);
	return (t, r, i) => r === "__v_isReactive" ? !e : r === "__v_isReadonly" ? e : r === "__v_raw" ? t : Reflect.get(f(n, r) && r in t ? n : t, r, i);
}
var Tt = { get: /* @__PURE__ */ wt(!1, !1) }, Et = { get: /* @__PURE__ */ wt(!1, !0) }, Dt = { get: /* @__PURE__ */ wt(!0, !1) }, Ot = /* @__PURE__ */ new WeakMap(), kt = /* @__PURE__ */ new WeakMap(), At = /* @__PURE__ */ new WeakMap(), jt = /* @__PURE__ */ new WeakMap();
function Mt(e) {
	switch (e) {
		case "Object":
		case "Array": return 1;
		case "Map":
		case "Set":
		case "WeakMap":
		case "WeakSet": return 2;
		default: return 0;
	}
}
// @__NO_SIDE_EFFECTS__
function Nt(e) {
	return /* @__PURE__ */ Rt(e) ? e : It(e, !1, gt, Tt, Ot);
}
// @__NO_SIDE_EFFECTS__
function Pt(e) {
	return It(e, !1, vt, Et, kt);
}
// @__NO_SIDE_EFFECTS__
function Ft(e) {
	return It(e, !0, _t, Dt, At);
}
function It(e, t, n, r, i) {
	if (!b(e) || e.__v_raw && !(t && e.__v_isReactive) || e.__v_skip || !Object.isExtensible(e)) return e;
	let a = i.get(e);
	if (a) return a;
	let o = Mt(w(e));
	if (o === 0) return e;
	let s = new Proxy(e, o === 2 ? r : n);
	return i.set(e, s), s;
}
// @__NO_SIDE_EFFECTS__
function Lt(e) {
	return /* @__PURE__ */ Rt(e) ? /* @__PURE__ */ Lt(e.__v_raw) : !!(e && e.__v_isReactive);
}
// @__NO_SIDE_EFFECTS__
function Rt(e) {
	return !!(e && e.__v_isReadonly);
}
// @__NO_SIDE_EFFECTS__
function zt(e) {
	return !!(e && e.__v_isShallow);
}
// @__NO_SIDE_EFFECTS__
function Bt(e) {
	return e ? !!e.__v_raw : !1;
}
// @__NO_SIDE_EFFECTS__
function L(e) {
	let t = e && e.__v_raw;
	return t ? /* @__PURE__ */ L(t) : e;
}
function Vt(e) {
	return !f(e, "__v_skip") && Object.isExtensible(e) && re(e, "__v_skip", !0), e;
}
var Ht = (e) => b(e) ? /* @__PURE__ */ Nt(e) : e, Ut = (e) => b(e) ? /* @__PURE__ */ Ft(e) : e;
// @__NO_SIDE_EFFECTS__
function Wt(e) {
	return e ? e.__v_isRef === !0 : !1;
}
// @__NO_SIDE_EFFECTS__
function R(e) {
	return Kt(e, !1);
}
// @__NO_SIDE_EFFECTS__
function Gt(e) {
	return Kt(e, !0);
}
function Kt(e, t) {
	return /* @__PURE__ */ Wt(e) ? e : new qt(e, t);
}
var qt = class {
	constructor(e, t) {
		this.dep = new Ke(), this.__v_isRef = !0, this.__v_isShallow = !1, this._rawValue = t ? e : /* @__PURE__ */ L(e), this._value = t ? e : Ht(e), this.__v_isShallow = t;
	}
	get value() {
		return this.dep.track(), this._value;
	}
	set value(e) {
		let t = this._rawValue, n = this.__v_isShallow || /* @__PURE__ */ zt(e) || /* @__PURE__ */ Rt(e);
		e = n ? e : /* @__PURE__ */ L(e), N(e, t) && (this._rawValue = e, this._value = n ? e : Ht(e), this.dep.trigger());
	}
};
function z(e) {
	return /* @__PURE__ */ Wt(e) ? e.value : e;
}
var Jt = {
	get: (e, t, n) => t === "__v_raw" ? e : z(Reflect.get(e, t, n)),
	set: (e, t, n, r) => {
		let i = e[t];
		return /* @__PURE__ */ Wt(i) && !/* @__PURE__ */ Wt(n) ? (i.value = n, !0) : Reflect.set(e, t, n, r);
	}
};
function Yt(e) {
	return /* @__PURE__ */ Lt(e) ? e : new Proxy(e, Jt);
}
var Xt = class {
	constructor(e) {
		this.__v_isRef = !0, this._value = void 0;
		let t = this.dep = new Ke(), { get: n, set: r } = e(t.track.bind(t), t.trigger.bind(t));
		this._get = n, this._set = r;
	}
	get value() {
		return this._value = this._get();
	}
	set value(e) {
		this._set(e);
	}
};
function Zt(e) {
	return new Xt(e);
}
var Qt = class {
	constructor(e, t, n) {
		this.fn = e, this.setter = t, this._value = void 0, this.dep = new Ke(this), this.__v_isRef = !0, this.deps = void 0, this.depsTail = void 0, this.flags = 16, this.globalVersion = We - 1, this.next = void 0, this.effect = this, this.__v_isReadonly = !t, this.isSSR = n;
	}
	notify() {
		if (this.flags |= 16, !(this.flags & 8) && I !== this) return Ae(this, !0), !0;
	}
	get value() {
		let e = this.dep.track();
		return Ie(this), e && (e.version = this.dep.version), this._value;
	}
	set value(e) {
		this.setter && this.setter(e);
	}
};
// @__NO_SIDE_EFFECTS__
function $t(e, t, n = !1) {
	let r, i;
	return _(e) ? r = e : (r = e.get, i = e.set), new Qt(r, i, n);
}
var en = {}, tn = /* @__PURE__ */ new WeakMap(), nn = void 0;
function rn(e, t = !1, n = nn) {
	if (n) {
		let t = tn.get(n);
		t || tn.set(n, t = []), t.push(e);
	}
}
function an(e, t, n = r) {
	let { immediate: i, deep: o, once: s, scheduler: c, augmentJob: l, call: d } = n, f = (e) => o ? e : /* @__PURE__ */ zt(e) || o === !1 || o === 0 ? on(e, 1) : on(e), m, h, g, v, y = !1, b = !1;
	if (/* @__PURE__ */ Wt(e) ? (h = () => e.value, y = /* @__PURE__ */ zt(e)) : /* @__PURE__ */ Lt(e) ? (h = () => f(e), y = !0) : p(e) ? (b = !0, y = e.some((e) => /* @__PURE__ */ Lt(e) || /* @__PURE__ */ zt(e)), h = () => e.map((e) => {
		if (/* @__PURE__ */ Wt(e)) return e.value;
		if (/* @__PURE__ */ Lt(e)) return f(e);
		if (_(e)) return d ? d(e, 2) : e();
	})) : h = _(e) ? t ? d ? () => d(e, 2) : e : () => {
		if (g) {
			Ve();
			try {
				g();
			} finally {
				He();
			}
		}
		let t = nn;
		nn = m;
		try {
			return d ? d(e, 3, [v]) : e(v);
		} finally {
			nn = t;
		}
	} : a, t && o) {
		let e = h, t = o === !0 ? Infinity : o;
		h = () => on(e(), t);
	}
	let x = we(), S = () => {
		m.stop(), x && x.active && u(x.effects, m);
	};
	if (s && t) {
		let e = t;
		t = (...t) => {
			let n = e(...t);
			return S(), n;
		};
	}
	let C = b ? Array(e.length).fill(en) : en, w = (e) => {
		if (!(!(m.flags & 1) || !m.dirty && !e)) if (t) {
			let n = m.run();
			if (e || o || y || (b ? n.some((e, t) => N(e, C[t])) : N(n, C))) {
				g && g();
				let e = nn;
				nn = m;
				try {
					let e = [
						n,
						C === en ? void 0 : b && C[0] === en ? [] : C,
						v
					];
					C = n, d ? d(t, 3, e) : t(...e);
				} finally {
					nn = e;
				}
			}
		} else m.run();
	};
	return l && l(w), m = new Ee(h), m.scheduler = c ? () => c(w, !1) : w, v = (e) => rn(e, !1, m), g = m.onStop = () => {
		let e = tn.get(m);
		if (e) {
			if (d) d(e, 4);
			else for (let t of e) t();
			tn.delete(m);
		}
	}, t ? i ? w(!0) : C = m.run() : c ? c(w.bind(null, !0), !0) : m.run(), S.pause = m.pause.bind(m), S.resume = m.resume.bind(m), S.stop = S, S;
}
function on(e, t = Infinity, n) {
	if (t <= 0 || !b(e) || e.__v_skip || (n ||= /* @__PURE__ */ new Map(), (n.get(e) || 0) >= t)) return e;
	if (n.set(e, t), t--, /* @__PURE__ */ Wt(e)) on(e.value, t, n);
	else if (p(e)) for (let r = 0; r < e.length; r++) on(e[r], t, n);
	else if (h(e) || m(e)) e.forEach((e) => {
		on(e, t, n);
	});
	else if (T(e)) {
		for (let r in e) on(e[r], t, n);
		for (let r of Object.getOwnPropertySymbols(e)) Object.prototype.propertyIsEnumerable.call(e, r) && on(e[r], t, n);
	}
	return e;
}
//#endregion
//#region node_modules/@vue/runtime-core/dist/runtime-core.esm-bundler.js
function sn(e, t, n, r) {
	try {
		return r ? e(...r) : e();
	} catch (e) {
		ln(e, t, n);
	}
}
function cn(e, t, n, r) {
	if (_(e)) {
		let i = sn(e, t, n, r);
		return i && x(i) && i.catch((e) => {
			ln(e, t, n);
		}), i;
	}
	if (p(e)) {
		let i = [];
		for (let a = 0; a < e.length; a++) i.push(cn(e[a], t, n, r));
		return i;
	}
}
function ln(e, t, n, i = !0) {
	let a = t ? t.vnode : null, { errorHandler: o, throwUnhandledErrorInProduction: s } = t && t.appContext.config || r;
	if (t) {
		let r = t.parent, i = t.proxy, a = `https://vuejs.org/error-reference/#runtime-${n}`;
		for (; r;) {
			let t = r.ec;
			if (t) {
				for (let n = 0; n < t.length; n++) if (t[n](e, i, a) === !1) return;
			}
			r = r.parent;
		}
		if (o) {
			Ve(), sn(o, null, 10, [
				e,
				i,
				a
			]), He();
			return;
		}
	}
	un(e, n, a, i, s);
}
function un(e, t, n, r = !0, i = !1) {
	if (i) throw e;
	console.error(e);
}
var dn = [], fn = -1, pn = [], mn = null, hn = 0, gn = /* @__PURE__ */ Promise.resolve(), _n = null;
function vn(e) {
	let t = _n || gn;
	return e ? t.then(this ? e.bind(this) : e) : t;
}
function yn(e) {
	let t = fn + 1, n = dn.length;
	for (; t < n;) {
		let r = t + n >>> 1, i = dn[r], a = Tn(i);
		a < e || a === e && i.flags & 2 ? t = r + 1 : n = r;
	}
	return t;
}
function bn(e) {
	if (!(e.flags & 1)) {
		let t = Tn(e), n = dn[dn.length - 1];
		!n || !(e.flags & 2) && t >= Tn(n) ? dn.push(e) : dn.splice(yn(t), 0, e), e.flags |= 1, xn();
	}
}
function xn() {
	_n ||= gn.then(En);
}
function Sn(e) {
	p(e) ? pn.push(...e) : mn && e.id === -1 ? mn.splice(hn + 1, 0, e) : e.flags & 1 || (pn.push(e), e.flags |= 1), xn();
}
function Cn(e, t, n = fn + 1) {
	for (; n < dn.length; n++) {
		let t = dn[n];
		if (t && t.flags & 2) {
			if (e && t.id !== e.uid) continue;
			dn.splice(n, 1), n--, t.flags & 4 && (t.flags &= -2), t(), t.flags & 4 || (t.flags &= -2);
		}
	}
}
function wn(e) {
	if (pn.length) {
		let e = [...new Set(pn)].sort((e, t) => Tn(e) - Tn(t));
		if (pn.length = 0, mn) {
			mn.push(...e);
			return;
		}
		for (mn = e, hn = 0; hn < mn.length; hn++) {
			let e = mn[hn];
			e.flags & 4 && (e.flags &= -2), e.flags & 8 || e(), e.flags &= -2;
		}
		mn = null, hn = 0;
	}
}
var Tn = (e) => e.id == null ? e.flags & 2 ? -1 : Infinity : e.id;
function En(e) {
	try {
		for (fn = 0; fn < dn.length; fn++) {
			let e = dn[fn];
			e && !(e.flags & 8) && (e.flags & 4 && (e.flags &= -2), sn(e, e.i, e.i ? 15 : 14), e.flags & 4 || (e.flags &= -2));
		}
	} finally {
		for (; fn < dn.length; fn++) {
			let e = dn[fn];
			e && (e.flags &= -2);
		}
		fn = -1, dn.length = 0, wn(e), _n = null, (dn.length || pn.length) && En(e);
	}
}
var Dn = null, On = null;
function kn(e) {
	let t = Dn;
	return Dn = e, On = e && e.type.__scopeId || null, t;
}
function An(e, t = Dn, n) {
	if (!t || e._n) return e;
	let r = (...n) => {
		r._d && ga(-1);
		let i = kn(t), a;
		try {
			a = e(...n);
		} finally {
			kn(i), r._d && ga(1);
		}
		return a;
	};
	return r._n = !0, r._c = !0, r._d = !0, r;
}
function B(e, t) {
	if (Dn === null) return e;
	let n = Ya(Dn), i = e.dirs ||= [];
	for (let e = 0; e < t.length; e++) {
		let [a, o, s, c = r] = t[e];
		a && (_(a) && (a = {
			mounted: a,
			updated: a
		}), a.deep && on(o), i.push({
			dir: a,
			instance: n,
			value: o,
			oldValue: void 0,
			arg: s,
			modifiers: c
		}));
	}
	return e;
}
function jn(e, t, n, r) {
	let i = e.dirs, a = t && t.dirs;
	for (let o = 0; o < i.length; o++) {
		let s = i[o];
		a && (s.oldValue = a[o].value);
		let c = s.dir[r];
		c && (Ve(), cn(c, n, 8, [
			e.el,
			s,
			e,
			t
		]), He());
	}
}
function Mn(e, t) {
	if (Na) {
		let n = Na.provides, r = Na.parent && Na.parent.provides;
		r === n && (n = Na.provides = Object.create(r)), n[e] = t;
	}
}
function Nn(e, t, n = !1) {
	let r = Pa();
	if (r || vi) {
		let i = vi ? vi._context.provides : r ? r.parent == null || r.ce ? r.vnode.appContext && r.vnode.appContext.provides : r.parent.provides : void 0;
		if (i && e in i) return i[e];
		if (arguments.length > 1) return n && _(t) ? t.call(r && r.proxy) : t;
	}
}
var Pn = /* @__PURE__ */ Symbol.for("v-scx"), Fn = () => Nn(Pn);
function In(e, t) {
	return Rn(e, null, { flush: "sync" });
}
function Ln(e, t, n) {
	return Rn(e, t, n);
}
function Rn(e, t, n = r) {
	let { immediate: i, deep: o, flush: s, once: c } = n, u = l({}, n), d = t && i || !t && s !== "post", f;
	if (Ba) {
		if (s === "sync") {
			let e = Fn();
			f = e.__watcherHandles ||= [];
		} else if (!d) {
			let e = () => {};
			return e.stop = a, e.resume = a, e.pause = a, e;
		}
	}
	let p = Na;
	u.call = (e, t, n) => cn(e, p, t, n);
	let m = !1;
	s === "post" ? u.scheduler = (e) => {
		Xi(e, p && p.suspense);
	} : s !== "sync" && (m = !0, u.scheduler = (e, t) => {
		t ? e() : bn(e);
	}), u.augmentJob = (e) => {
		t && (e.flags |= 4), m && (e.flags |= 2, p && (e.id = p.uid, e.i = p));
	};
	let h = an(e, t, u);
	return Ba && (f ? f.push(h) : d && h()), h;
}
function zn(e, t, n) {
	let r = this.proxy, i = v(e) ? e.includes(".") ? Bn(r, e) : () => r[e] : e.bind(r, r), a;
	_(t) ? a = t : (a = t.handler, n = t);
	let o = La(this), s = Rn(i, a.bind(r), n);
	return o(), s;
}
function Bn(e, t) {
	let n = t.split(".");
	return () => {
		let t = e;
		for (let e = 0; e < n.length && t; e++) t = t[n[e]];
		return t;
	};
}
var Vn = /* @__PURE__ */ new WeakMap(), Hn = /* @__PURE__ */ Symbol("_vte"), Un = (e) => e.__isTeleport, Wn = (e) => e && (e.disabled || e.disabled === ""), Gn = (e) => e && (e.defer || e.defer === ""), Kn = (e) => typeof SVGElement < "u" && e instanceof SVGElement, qn = (e) => typeof MathMLElement == "function" && e instanceof MathMLElement, Jn = (e, t) => {
	let n = e && e.to;
	return v(n) ? t ? t(n) : null : n;
}, Yn = {
	name: "Teleport",
	__isTeleport: !0,
	process(e, t, n, r, i, a, o, s, c, l) {
		let { mc: u, pc: d, pbc: f, o: { insert: p, querySelector: m, createText: h, createComment: g, parentNode: _ } } = l, v = Wn(t.props), { dynamicChildren: y } = t, b = (e, t, n) => {
			e.shapeFlag & 16 && u(e.children, t, n, i, a, o, s, c);
		}, x = (e = t) => {
			let n = Wn(e.props), r = e.target = Jn(e.props, m), a = er(r, e, h, p);
			r && (o !== "svg" && Kn(r) ? o = "svg" : o !== "mathml" && qn(r) && (o = "mathml"), i && i.isCE && (i.ce._teleportTargets || (i.ce._teleportTargets = /* @__PURE__ */ new Set())).add(r), n || (b(e, r, a), $n(e, !1)));
		}, S = (e) => {
			let t = () => {
				Vn.get(e) === t && (Vn.delete(e), Wn(e.props) && (b(e, _(e.el) || n, e.anchor), $n(e, !0)), x(e));
			};
			Vn.set(e, t), Xi(t, a);
		};
		if (e == null) {
			let e = t.el = h(""), i = t.anchor = h("");
			if (p(e, n, r), p(i, n, r), Gn(t.props) || a && a.pendingBranch) {
				S(t);
				return;
			}
			v && (b(t, n, i), $n(t, !0)), x();
		} else {
			t.el = e.el;
			let r = t.anchor = e.anchor, u = Vn.get(e);
			if (u) {
				u.flags |= 8, Vn.delete(e), S(t);
				return;
			}
			t.targetStart = e.targetStart;
			let p = t.target = e.target, h = t.targetAnchor = e.targetAnchor, g = Wn(e.props), _ = g ? n : p, b = g ? r : h;
			if (o === "svg" || Kn(p) ? o = "svg" : (o === "mathml" || qn(p)) && (o = "mathml"), y ? (f(e.dynamicChildren, y, _, i, a, o, s), na(e, t, !0)) : c || d(e, t, _, b, i, a, o, s, !1), v) g ? t.props && e.props && t.props.to !== e.props.to && (t.props.to = e.props.to) : Xn(t, n, r, l, 1);
			else if ((t.props && t.props.to) !== (e.props && e.props.to)) {
				let e = t.target = Jn(t.props, m);
				e && Xn(t, e, null, l, 0);
			} else g && Xn(t, p, h, l, 1);
			$n(t, v);
		}
	},
	remove(e, t, n, { um: r, o: { remove: i } }, a) {
		let { shapeFlag: o, children: s, anchor: c, targetStart: l, targetAnchor: u, target: d, props: f } = e, p = a || !Wn(f), m = Vn.get(e);
		if (m && (m.flags |= 8, Vn.delete(e)), d && (i(l), i(u)), a && i(c), !m && o & 16) for (let e = 0; e < s.length; e++) {
			let i = s[e];
			r(i, t, n, p, !!i.dynamicChildren);
		}
	},
	move: Xn,
	hydrate: Zn
};
function Xn(e, t, n, { o: { insert: r }, m: i }, a = 2) {
	a === 0 && r(e.targetAnchor, t, n);
	let { el: o, anchor: s, shapeFlag: c, children: l, props: u } = e, d = a === 2;
	if (d && r(o, t, n), !Vn.has(e) && (!d || Wn(u)) && c & 16) for (let e = 0; e < l.length; e++) i(l[e], t, n, 2);
	d && r(s, t, n);
}
function Zn(e, t, n, r, i, a, { o: { nextSibling: o, parentNode: s, querySelector: c, insert: l, createText: u } }, d) {
	function f(e, n) {
		let r = n;
		for (; r;) {
			if (r && r.nodeType === 8) {
				if (r.data === "teleport start anchor") t.targetStart = r;
				else if (r.data === "teleport anchor") {
					t.targetAnchor = r, e._lpa = t.targetAnchor && o(t.targetAnchor);
					break;
				}
			}
			r = o(r);
		}
	}
	function p(e, t) {
		t.anchor = d(o(e), t, s(e), n, r, i, a);
	}
	let m = t.target = Jn(t.props, c), h = Wn(t.props);
	if (m) {
		let c = m._lpa || m.firstChild;
		t.shapeFlag & 16 && (h ? (p(e, t), f(m, c), t.targetAnchor || er(m, t, u, l, s(e) === m ? e : null)) : (t.anchor = o(e), f(m, c), t.targetAnchor || er(m, t, u, l), d(c && o(c), t, m, n, r, i, a))), $n(t, h);
	} else h && t.shapeFlag & 16 && (p(e, t), t.targetStart = e, t.targetAnchor = o(e));
	return t.anchor && o(t.anchor);
}
var Qn = Yn;
function $n(e, t) {
	let n = e.ctx;
	if (n && n.ut) {
		let r, i;
		for (t ? (r = e.el, i = e.anchor) : (r = e.targetStart, i = e.targetAnchor); r && r !== i;) r.nodeType === 1 && r.setAttribute("data-v-owner", n.uid), r = r.nextSibling;
		n.ut();
	}
}
function er(e, t, n, r, i = null) {
	let a = t.targetStart = n(""), o = t.targetAnchor = n("");
	return a[Hn] = o, e && (r(a, e, i), r(o, e, i)), o;
}
var tr = /* @__PURE__ */ Symbol("_leaveCb"), nr = /* @__PURE__ */ Symbol("_enterCb");
function rr() {
	let e = {
		isMounted: !1,
		isLeaving: !1,
		isUnmounting: !1,
		leavingVNodes: /* @__PURE__ */ new Map()
	};
	return Mr(() => {
		e.isMounted = !0;
	}), Fr(() => {
		e.isUnmounting = !0;
	}), e;
}
var ir = [Function, Array], ar = {
	mode: String,
	appear: Boolean,
	persisted: Boolean,
	onBeforeEnter: ir,
	onEnter: ir,
	onAfterEnter: ir,
	onEnterCancelled: ir,
	onBeforeLeave: ir,
	onLeave: ir,
	onAfterLeave: ir,
	onLeaveCancelled: ir,
	onBeforeAppear: ir,
	onAppear: ir,
	onAfterAppear: ir,
	onAppearCancelled: ir
}, or = (e) => {
	let t = e.subTree;
	return t.component ? or(t.component) : t;
}, sr = {
	name: "BaseTransition",
	props: ar,
	setup(e, { slots: t }) {
		let n = Pa(), r = rr();
		return () => {
			let i = t.default && hr(t.default(), !0), a = i && i.length ? cr(i) : n.subTree ? Y() : void 0;
			if (!a) return;
			let o = /* @__PURE__ */ L(e), { mode: s } = o;
			if (r.isLeaving) return fr(a);
			let c = pr(a);
			if (!c) return fr(a);
			let l = dr(c, o, r, n, (e) => l = e);
			c.type !== ua && mr(c, l);
			let u = n.subTree && pr(n.subTree);
			if (u && u.type !== ua && !ya(u, c) && or(n).type !== ua) {
				let e = dr(u, o, r, n);
				if (mr(u, e), s === "out-in" && c.type !== ua) return r.isLeaving = !0, e.afterLeave = () => {
					r.isLeaving = !1, n.job.flags & 8 || n.update(), delete e.afterLeave, u = void 0;
				}, fr(a);
				s === "in-out" && c.type !== ua ? e.delayLeave = (e, t, n) => {
					let i = ur(r, u);
					i[String(u.key)] = u, e[tr] = () => {
						t(), e[tr] = void 0, delete l.delayedLeave, u = void 0;
					}, l.delayedLeave = () => {
						n(), delete l.delayedLeave, u = void 0;
					};
				} : u = void 0;
			} else u &&= void 0;
			return a;
		};
	}
};
function cr(e) {
	let t = e[0];
	if (e.length > 1) {
		for (let n of e) if (n.type !== ua) {
			t = n;
			break;
		}
	}
	return t;
}
var lr = sr;
function ur(e, t) {
	let { leavingVNodes: n } = e, r = n.get(t.type);
	return r || (r = /* @__PURE__ */ Object.create(null), n.set(t.type, r)), r;
}
function dr(e, t, n, r, i) {
	let { appear: a, mode: o, persisted: s = !1, onBeforeEnter: c, onEnter: l, onAfterEnter: u, onEnterCancelled: d, onBeforeLeave: f, onLeave: m, onAfterLeave: h, onLeaveCancelled: g, onBeforeAppear: _, onAppear: v, onAfterAppear: y, onAppearCancelled: b } = t, x = String(e.key), S = ur(n, e), C = (e, t) => {
		e && cn(e, r, 9, t);
	}, w = (e, t) => {
		let n = t[1];
		C(e, t), p(e) ? e.every((e) => e.length <= 1) && n() : e.length <= 1 && n();
	}, T = {
		mode: o,
		persisted: s,
		beforeEnter(t) {
			let r = c;
			if (!n.isMounted) if (a) r = _ || c;
			else return;
			t[tr] && t[tr](!0);
			let i = S[x];
			i && ya(e, i) && i.el[tr] && i.el[tr](), C(r, [t]);
		},
		enter(t) {
			if (S[x] === e) return;
			let r = l, i = u, o = d;
			if (!n.isMounted) if (a) r = v || l, i = y || u, o = b || d;
			else return;
			let s = !1;
			t[nr] = (e) => {
				s || (s = !0, C(e ? o : i, [t]), T.delayedLeave && T.delayedLeave(), t[nr] = void 0);
			};
			let c = t[nr].bind(null, !1);
			r ? w(r, [t, c]) : c();
		},
		leave(t, r) {
			let i = String(e.key);
			if (t[nr] && t[nr](!0), n.isUnmounting) return r();
			C(f, [t]);
			let a = !1;
			t[tr] = (n) => {
				a || (a = !0, r(), C(n ? g : h, [t]), t[tr] = void 0, S[i] === e && delete S[i]);
			};
			let o = t[tr].bind(null, !1);
			S[i] = e, m ? w(m, [t, o]) : o();
		},
		clone(e) {
			let a = dr(e, t, n, r, i);
			return i && i(a), a;
		}
	};
	return T;
}
function fr(e) {
	if (wr(e)) return e = wa(e), e.children = null, e;
}
function pr(e) {
	if (!wr(e)) return Un(e.type) && e.children ? cr(e.children) : e;
	if (e.component) return e.component.subTree;
	let { shapeFlag: t, children: n } = e;
	if (n) {
		if (t & 16) return n[0];
		if (t & 32 && _(n.default)) return n.default();
	}
}
function mr(e, t) {
	e.shapeFlag & 6 && e.component ? (e.transition = t, mr(e.component.subTree, t)) : e.shapeFlag & 128 ? (e.ssContent.transition = t.clone(e.ssContent), e.ssFallback.transition = t.clone(e.ssFallback)) : e.transition = t;
}
function hr(e, t = !1, n) {
	let r = [], i = 0;
	for (let a = 0; a < e.length; a++) {
		let o = e[a], s = n == null ? o.key : String(n) + String(o.key == null ? a : o.key);
		o.type === H ? (o.patchFlag & 128 && i++, r = r.concat(hr(o.children, t, s))) : (t || o.type !== ua) && r.push(s == null ? o : wa(o, { key: s }));
	}
	if (i > 1) for (let e = 0; e < r.length; e++) r[e].patchFlag = -2;
	return r;
}
// @__NO_SIDE_EFFECTS__
function gr(e, t) {
	return _(e) ? /* @__PURE__ */ l({ name: e.name }, t, { setup: e }) : e;
}
function _r() {
	let e = Pa();
	return e ? (e.appContext.config.idPrefix || "v") + "-" + e.ids[0] + e.ids[1]++ : "";
}
function vr(e) {
	e.ids = [
		e.ids[0] + e.ids[2]++ + "-",
		0,
		0
	];
}
function yr(e, t) {
	let n;
	return !!((n = Object.getOwnPropertyDescriptor(e, t)) && !n.configurable);
}
var br = /* @__PURE__ */ new WeakMap();
function xr(e, t, n, i, a = !1) {
	if (p(e)) {
		e.forEach((e, r) => xr(e, t && (p(t) ? t[r] : t), n, i, a));
		return;
	}
	if (Cr(i) && !a) {
		i.shapeFlag & 512 && i.type.__asyncResolved && i.component.subTree.component && xr(e, t, n, i.component.subTree);
		return;
	}
	let s = i.shapeFlag & 4 ? Ya(i.component) : i.el, c = a ? null : s, { i: l, r: d } = e, m = t && t.r, h = l.refs === r ? l.refs = {} : l.refs, g = l.setupState, y = /* @__PURE__ */ L(g), b = g === r ? o : (e) => yr(h, e) ? !1 : f(y, e), x = (e, t) => !(t && yr(h, t));
	if (m != null && m !== d) {
		if (Sr(t), v(m)) h[m] = null, b(m) && (g[m] = null);
		else if (/* @__PURE__ */ Wt(m)) {
			let e = t;
			x(m, e.k) && (m.value = null), e.k && (h[e.k] = null);
		}
	}
	if (_(d)) sn(d, l, 12, [c, h]);
	else {
		let t = v(d), r = /* @__PURE__ */ Wt(d);
		if (t || r) {
			let i = () => {
				if (e.f) {
					let n = t ? b(d) ? g[d] : h[d] : x(d) || !e.k ? d.value : h[e.k];
					if (a) p(n) && u(n, s);
					else if (p(n)) n.includes(s) || n.push(s);
					else if (t) h[d] = [s], b(d) && (g[d] = h[d]);
					else {
						let t = [s];
						x(d, e.k) && (d.value = t), e.k && (h[e.k] = t);
					}
				} else t ? (h[d] = c, b(d) && (g[d] = c)) : r && (x(d, e.k) && (d.value = c), e.k && (h[e.k] = c));
			};
			if (c) {
				let t = () => {
					i(), br.delete(e);
				};
				t.id = -1, br.set(e, t), Xi(t, n);
			} else Sr(e), i();
		}
	}
}
function Sr(e) {
	let t = br.get(e);
	t && (t.flags |= 8, br.delete(e));
}
se().requestIdleCallback, se().cancelIdleCallback;
var Cr = (e) => !!e.type.__asyncLoader, wr = (e) => e.type.__isKeepAlive;
function Tr(e, t) {
	Dr(e, "a", t);
}
function Er(e, t) {
	Dr(e, "da", t);
}
function Dr(e, t, n = Na) {
	let r = e.__wdc ||= () => {
		let t = n;
		for (; t;) {
			if (t.isDeactivated) return;
			t = t.parent;
		}
		return e();
	};
	if (kr(t, r, n), n) {
		let e = n.parent;
		for (; e && e.parent;) wr(e.parent.vnode) && Or(r, t, n, e), e = e.parent;
	}
}
function Or(e, t, n, r) {
	let i = kr(t, e, r, !0);
	Ir(() => {
		u(r[t], i);
	}, n);
}
function kr(e, t, n = Na, r = !1) {
	if (n) {
		let i = n[e] || (n[e] = []), a = t.__weh ||= (...r) => {
			Ve();
			let i = La(n), a = cn(t, n, e, r);
			return i(), He(), a;
		};
		return r ? i.unshift(a) : i.push(a), a;
	}
}
var Ar = (e) => (t, n = Na) => {
	(!Ba || e === "sp") && kr(e, (...e) => t(...e), n);
}, jr = Ar("bm"), Mr = Ar("m"), Nr = Ar("bu"), Pr = Ar("u"), Fr = Ar("bum"), Ir = Ar("um"), Lr = Ar("sp"), Rr = Ar("rtg"), zr = Ar("rtc");
function Br(e, t = Na) {
	kr("ec", e, t);
}
var Vr = "components", Hr = /* @__PURE__ */ Symbol.for("v-ndc");
function Ur(e) {
	return v(e) ? Wr(Vr, e, !1) || e : e || Hr;
}
function Wr(e, t, n = !0, r = !1) {
	let i = Dn || Na;
	if (i) {
		let n = i.type;
		if (e === Vr) {
			let e = Xa(n, !1);
			if (e && (e === t || e === k(t) || e === M(k(t)))) return n;
		}
		let a = Gr(i[e] || n[e], t) || Gr(i.appContext[e], t);
		return !a && r ? n : a;
	}
}
function Gr(e, t) {
	return e && (e[t] || e[k(t)] || e[M(k(t))]);
}
function V(e, t, n, r) {
	let i, a = n && n[r], o = p(e);
	if (o || v(e)) {
		let n = o && /* @__PURE__ */ Lt(e), r = !1, s = !1;
		n && (r = !/* @__PURE__ */ zt(e), s = /* @__PURE__ */ Rt(e), e = tt(e)), i = Array(e.length);
		for (let n = 0, o = e.length; n < o; n++) i[n] = t(r ? s ? Ut(Ht(e[n])) : Ht(e[n]) : e[n], n, void 0, a && a[n]);
	} else if (typeof e == "number") {
		i = Array(e);
		for (let n = 0; n < e; n++) i[n] = t(n + 1, n, void 0, a && a[n]);
	} else if (b(e)) if (e[Symbol.iterator]) i = Array.from(e, (e, n) => t(e, n, void 0, a && a[n]));
	else {
		let n = Object.keys(e);
		i = Array(n.length);
		for (let r = 0, o = n.length; r < o; r++) {
			let o = n[r];
			i[r] = t(e[o], o, r, a && a[r]);
		}
	}
	else i = [];
	return n && (n[r] = i), i;
}
function Kr(e, t, n = {}, r, i) {
	if (Dn.ce || Dn.parent && Cr(Dn.parent) && Dn.parent.ce) {
		let e = Object.keys(n).length > 0;
		return t !== "default" && (n.name = t), U(), G(H, null, [q("slot", n, r && r())], e ? -2 : 64);
	}
	let a = e[t];
	a && a._c && (a._d = !1), U();
	let o = a && qr(a(n)), s = n.key || o && o.key, c = G(H, { key: (s && !y(s) ? s : `_${t}`) + (!o && r ? "_fb" : "") }, o || (r ? r() : []), o && e._ === 1 ? 64 : -2);
	return !i && c.scopeId && (c.slotScopeIds = [c.scopeId + "-s"]), a && a._c && (a._d = !0), c;
}
function qr(e) {
	return e.some((e) => va(e) ? !(e.type === ua || e.type === H && !qr(e.children)) : !0) ? e : null;
}
var Jr = (e) => e ? za(e) ? Ya(e) : Jr(e.parent) : null, Yr = /* @__PURE__ */ l(/* @__PURE__ */ Object.create(null), {
	$: (e) => e,
	$el: (e) => e.vnode.el,
	$data: (e) => e.data,
	$props: (e) => e.props,
	$attrs: (e) => e.attrs,
	$slots: (e) => e.slots,
	$refs: (e) => e.refs,
	$parent: (e) => Jr(e.parent),
	$root: (e) => Jr(e.root),
	$host: (e) => e.ce,
	$emit: (e) => e.emit,
	$options: (e) => ai(e),
	$forceUpdate: (e) => e.f ||= () => {
		bn(e.update);
	},
	$nextTick: (e) => e.n ||= vn.bind(e.proxy),
	$watch: (e) => zn.bind(e)
}), Xr = (e, t) => e !== r && !e.__isScriptSetup && f(e, t), Zr = {
	get({ _: e }, t) {
		if (t === "__v_skip") return !0;
		let { ctx: n, setupState: i, data: a, props: o, accessCache: s, type: c, appContext: l } = e;
		if (t[0] !== "$") {
			let e = s[t];
			if (e !== void 0) switch (e) {
				case 1: return i[t];
				case 2: return a[t];
				case 4: return n[t];
				case 3: return o[t];
			}
			else if (Xr(i, t)) return s[t] = 1, i[t];
			else if (a !== r && f(a, t)) return s[t] = 2, a[t];
			else if (f(o, t)) return s[t] = 3, o[t];
			else if (n !== r && f(n, t)) return s[t] = 4, n[t];
			else ei && (s[t] = 0);
		}
		let u = Yr[t], d, p;
		if (u) return t === "$attrs" && Qe(e.attrs, "get", ""), u(e);
		if ((d = c.__cssModules) && (d = d[t])) return d;
		if (n !== r && f(n, t)) return s[t] = 4, n[t];
		if (p = l.config.globalProperties, f(p, t)) return p[t];
	},
	set({ _: e }, t, n) {
		let { data: i, setupState: a, ctx: o } = e;
		return Xr(a, t) ? (a[t] = n, !0) : i !== r && f(i, t) ? (i[t] = n, !0) : f(e.props, t) || t[0] === "$" && t.slice(1) in e ? !1 : (o[t] = n, !0);
	},
	has({ _: { data: e, setupState: t, accessCache: n, ctx: i, appContext: a, props: o, type: s } }, c) {
		let l;
		return !!(n[c] || e !== r && c[0] !== "$" && f(e, c) || Xr(t, c) || f(o, c) || f(i, c) || f(Yr, c) || f(a.config.globalProperties, c) || (l = s.__cssModules) && l[c]);
	},
	defineProperty(e, t, n) {
		return n.get == null ? f(n, "value") && this.set(e, t, n.value, null) : e._.accessCache[t] = 0, Reflect.defineProperty(e, t, n);
	}
};
function Qr(e) {
	return p(e) ? e.reduce((e, t) => (e[t] = null, e), {}) : e;
}
function $r(e, t) {
	return !e || !t ? e || t : p(e) && p(t) ? e.concat(t) : l({}, Qr(e), Qr(t));
}
var ei = !0;
function ti(e) {
	let t = ai(e), n = e.proxy, r = e.ctx;
	ei = !1, t.beforeCreate && ri(t.beforeCreate, e, "bc");
	let { data: i, computed: o, methods: s, watch: c, provide: l, inject: u, created: d, beforeMount: f, mounted: m, beforeUpdate: h, updated: g, activated: v, deactivated: y, beforeDestroy: x, beforeUnmount: S, destroyed: C, unmounted: w, render: T, renderTracked: E, renderTriggered: D, errorCaptured: O, serverPrefetch: ee, expose: k, inheritAttrs: A, components: j, directives: M, filters: te } = t;
	if (u && ni(u, r, null), s) for (let e in s) {
		let t = s[e];
		_(t) && (r[e] = t.bind(n));
	}
	if (i) {
		let t = i.call(n, n);
		b(t) && (e.data = /* @__PURE__ */ Nt(t));
	}
	if (ei = !0, o) for (let e in o) {
		let t = o[e], i = X({
			get: _(t) ? t.bind(n, n) : _(t.get) ? t.get.bind(n, n) : a,
			set: !_(t) && _(t.set) ? t.set.bind(n) : a
		});
		Object.defineProperty(r, e, {
			enumerable: !0,
			configurable: !0,
			get: () => i.value,
			set: (e) => i.value = e
		});
	}
	if (c) for (let e in c) ii(c[e], r, n, e);
	if (l) {
		let e = _(l) ? l.call(n) : l;
		Reflect.ownKeys(e).forEach((t) => {
			Mn(t, e[t]);
		});
	}
	d && ri(d, e, "c");
	function N(e, t) {
		p(t) ? t.forEach((t) => e(t.bind(n))) : t && e(t.bind(n));
	}
	if (N(jr, f), N(Mr, m), N(Nr, h), N(Pr, g), N(Tr, v), N(Er, y), N(Br, O), N(zr, E), N(Rr, D), N(Fr, S), N(Ir, w), N(Lr, ee), p(k)) if (k.length) {
		let t = e.exposed ||= {};
		k.forEach((e) => {
			Object.defineProperty(t, e, {
				get: () => n[e],
				set: (t) => n[e] = t,
				enumerable: !0
			});
		});
	} else e.exposed ||= {};
	T && e.render === a && (e.render = T), A != null && (e.inheritAttrs = A), j && (e.components = j), M && (e.directives = M), ee && vr(e);
}
function ni(e, t, n = a) {
	p(e) && (e = ui(e));
	for (let n in e) {
		let r = e[n], i;
		i = b(r) ? "default" in r ? Nn(r.from || n, r.default, !0) : Nn(r.from || n) : Nn(r), /* @__PURE__ */ Wt(i) ? Object.defineProperty(t, n, {
			enumerable: !0,
			configurable: !0,
			get: () => i.value,
			set: (e) => i.value = e
		}) : t[n] = i;
	}
}
function ri(e, t, n) {
	cn(p(e) ? e.map((e) => e.bind(t.proxy)) : e.bind(t.proxy), t, n);
}
function ii(e, t, n, r) {
	let i = r.includes(".") ? Bn(n, r) : () => n[r];
	if (v(e)) {
		let n = t[e];
		_(n) && Ln(i, n);
	} else if (_(e)) Ln(i, e.bind(n));
	else if (b(e)) if (p(e)) e.forEach((e) => ii(e, t, n, r));
	else {
		let r = _(e.handler) ? e.handler.bind(n) : t[e.handler];
		_(r) && Ln(i, r, e);
	}
}
function ai(e) {
	let t = e.type, { mixins: n, extends: r } = t, { mixins: i, optionsCache: a, config: { optionMergeStrategies: o } } = e.appContext, s = a.get(t), c;
	return s ? c = s : !i.length && !n && !r ? c = t : (c = {}, i.length && i.forEach((e) => oi(c, e, o, !0)), oi(c, t, o)), b(t) && a.set(t, c), c;
}
function oi(e, t, n, r = !1) {
	let { mixins: i, extends: a } = t;
	a && oi(e, a, n, !0), i && i.forEach((t) => oi(e, t, n, !0));
	for (let i in t) if (!(r && i === "expose")) {
		let r = si[i] || n && n[i];
		e[i] = r ? r(e[i], t[i]) : t[i];
	}
	return e;
}
var si = {
	data: ci,
	props: pi,
	emits: pi,
	methods: fi,
	computed: fi,
	beforeCreate: di,
	created: di,
	beforeMount: di,
	mounted: di,
	beforeUpdate: di,
	updated: di,
	beforeDestroy: di,
	beforeUnmount: di,
	destroyed: di,
	unmounted: di,
	activated: di,
	deactivated: di,
	errorCaptured: di,
	serverPrefetch: di,
	components: fi,
	directives: fi,
	watch: mi,
	provide: ci,
	inject: li
};
function ci(e, t) {
	return t ? e ? function() {
		return l(_(e) ? e.call(this, this) : e, _(t) ? t.call(this, this) : t);
	} : t : e;
}
function li(e, t) {
	return fi(ui(e), ui(t));
}
function ui(e) {
	if (p(e)) {
		let t = {};
		for (let n = 0; n < e.length; n++) t[e[n]] = e[n];
		return t;
	}
	return e;
}
function di(e, t) {
	return e ? [...new Set([].concat(e, t))] : t;
}
function fi(e, t) {
	return e ? l(/* @__PURE__ */ Object.create(null), e, t) : t;
}
function pi(e, t) {
	return e ? p(e) && p(t) ? [.../* @__PURE__ */ new Set([...e, ...t])] : l(/* @__PURE__ */ Object.create(null), Qr(e), Qr(t ?? {})) : t;
}
function mi(e, t) {
	if (!e) return t;
	if (!t) return e;
	let n = l(/* @__PURE__ */ Object.create(null), e);
	for (let r in t) n[r] = di(e[r], t[r]);
	return n;
}
function hi() {
	return {
		app: null,
		config: {
			isNativeTag: o,
			performance: !1,
			globalProperties: {},
			optionMergeStrategies: {},
			errorHandler: void 0,
			warnHandler: void 0,
			compilerOptions: {}
		},
		mixins: [],
		components: {},
		directives: {},
		provides: /* @__PURE__ */ Object.create(null),
		optionsCache: /* @__PURE__ */ new WeakMap(),
		propsCache: /* @__PURE__ */ new WeakMap(),
		emitsCache: /* @__PURE__ */ new WeakMap()
	};
}
var gi = 0;
function _i(e, t) {
	return function(n, r = null) {
		_(n) || (n = l({}, n)), r != null && !b(r) && (r = null);
		let i = hi(), a = /* @__PURE__ */ new WeakSet(), o = [], s = !1, c = i.app = {
			_uid: gi++,
			_component: n,
			_props: r,
			_container: null,
			_context: i,
			_instance: null,
			version: $a,
			get config() {
				return i.config;
			},
			set config(e) {},
			use(e, ...t) {
				return a.has(e) || (e && _(e.install) ? (a.add(e), e.install(c, ...t)) : _(e) && (a.add(e), e(c, ...t))), c;
			},
			mixin(e) {
				return i.mixins.includes(e) || i.mixins.push(e), c;
			},
			component(e, t) {
				return t ? (i.components[e] = t, c) : i.components[e];
			},
			directive(e, t) {
				return t ? (i.directives[e] = t, c) : i.directives[e];
			},
			mount(a, o, l) {
				if (!s) {
					let u = c._ceVNode || q(n, r);
					return u.appContext = i, l === !0 ? l = "svg" : l === !1 && (l = void 0), o && t ? t(u, a) : e(u, a, l), s = !0, c._container = a, a.__vue_app__ = c, Ya(u.component);
				}
			},
			onUnmount(e) {
				o.push(e);
			},
			unmount() {
				s && (cn(o, c._instance, 16), e(null, c._container), delete c._container.__vue_app__);
			},
			provide(e, t) {
				return i.provides[e] = t, c;
			},
			runWithContext(e) {
				let t = vi;
				vi = c;
				try {
					return e();
				} finally {
					vi = t;
				}
			}
		};
		return c;
	};
}
var vi = null;
function yi(e, t, n = r) {
	let i = Pa(), a = k(t), o = j(t), s = bi(e, a), c = Zt((s, c) => {
		let l, u = r, d;
		return In(() => {
			let t = e[a];
			N(l, t) && (l = t, c());
		}), {
			get() {
				return s(), n.get ? n.get(l) : l;
			},
			set(e) {
				let s = n.set ? n.set(e) : e;
				if (!N(s, l) && !(u !== r && N(e, u))) return;
				let f = i.vnode.props, p = !!(f && (t in f || a in f || o in f) && (`onUpdate:${t}` in f || `onUpdate:${a}` in f || `onUpdate:${o}` in f));
				p || (l = e, c()), i.emit(`update:${t}`, s), N(e, u) && (N(e, s) && !N(s, d) || p && u !== r && !N(s, l)) && c(), u = e, d = s;
			}
		};
	});
	return c[Symbol.iterator] = () => {
		let e = 0;
		return { next() {
			return e < 2 ? {
				value: e++ ? s || r : c,
				done: !1
			} : { done: !0 };
		} };
	}, c;
}
var bi = (e, t) => t === "modelValue" || t === "model-value" ? e.modelModifiers : e[`${t}Modifiers`] || e[`${k(t)}Modifiers`] || e[`${j(t)}Modifiers`];
function xi(e, t, ...n) {
	if (e.isUnmounted) return;
	let i = e.vnode.props || r, a = n, o = t.startsWith("update:"), s = o && bi(i, t.slice(7));
	s && (s.trim && (a = n.map((e) => v(e) ? e.trim() : e)), s.number && (a = n.map(ie)));
	let c, l = i[c = te(t)] || i[c = te(k(t))];
	!l && o && (l = i[c = te(j(t))]), l && cn(l, e, 6, a);
	let u = i[c + "Once"];
	if (u) {
		if (!e.emitted) e.emitted = {};
		else if (e.emitted[c]) return;
		e.emitted[c] = !0, cn(u, e, 6, a);
	}
}
var Si = /* @__PURE__ */ new WeakMap();
function Ci(e, t, n = !1) {
	let r = n ? Si : t.emitsCache, i = r.get(e);
	if (i !== void 0) return i;
	let a = e.emits, o = {}, s = !1;
	if (!_(e)) {
		let r = (e) => {
			let n = Ci(e, t, !0);
			n && (s = !0, l(o, n));
		};
		!n && t.mixins.length && t.mixins.forEach(r), e.extends && r(e.extends), e.mixins && e.mixins.forEach(r);
	}
	return !a && !s ? (b(e) && r.set(e, null), null) : (p(a) ? a.forEach((e) => o[e] = null) : l(o, a), b(e) && r.set(e, o), o);
}
function wi(e, t) {
	return !e || !s(t) ? !1 : (t = t.slice(2).replace(/Once$/, ""), f(e, t[0].toLowerCase() + t.slice(1)) || f(e, j(t)) || f(e, t));
}
function Ti(e) {
	let { type: t, vnode: n, proxy: r, withProxy: i, propsOptions: [a], slots: o, attrs: s, emit: l, render: u, renderCache: d, props: f, data: p, setupState: m, ctx: h, inheritAttrs: g } = e, _ = kn(e), v, y;
	try {
		if (n.shapeFlag & 4) {
			let e = i || r, t = e;
			v = Ta(u.call(t, e, d, f, m, p, h)), y = s;
		} else {
			let e = t;
			v = Ta(e.length > 1 ? e(f, {
				attrs: s,
				slots: o,
				emit: l
			}) : e(f, null)), y = t.props ? s : Ei(s);
		}
	} catch (t) {
		fa.length = 0, ln(t, e, 1), v = q(ua);
	}
	let b = v;
	if (y && g !== !1) {
		let e = Object.keys(y), { shapeFlag: t } = b;
		e.length && t & 7 && (a && e.some(c) && (y = Di(y, a)), b = wa(b, y, !1, !0));
	}
	return n.dirs && (b = wa(b, null, !1, !0), b.dirs = b.dirs ? b.dirs.concat(n.dirs) : n.dirs), n.transition && mr(b, n.transition), v = b, kn(_), v;
}
var Ei = (e) => {
	let t;
	for (let n in e) (n === "class" || n === "style" || s(n)) && ((t ||= {})[n] = e[n]);
	return t;
}, Di = (e, t) => {
	let n = {};
	for (let r in e) (!c(r) || !(r.slice(9) in t)) && (n[r] = e[r]);
	return n;
};
function Oi(e, t, n) {
	let { props: r, children: i, component: a } = e, { props: o, children: s, patchFlag: c } = t, l = a.emitsOptions;
	if (t.dirs || t.transition) return !0;
	if (n && c >= 0) {
		if (c & 1024) return !0;
		if (c & 16) return r ? ki(r, o, l) : !!o;
		if (c & 8) {
			let e = t.dynamicProps;
			for (let t = 0; t < e.length; t++) {
				let n = e[t];
				if (Ai(o, r, n) && !wi(l, n)) return !0;
			}
		}
	} else return (i || s) && (!s || !s.$stable) ? !0 : r === o ? !1 : r ? o ? ki(r, o, l) : !0 : !!o;
	return !1;
}
function ki(e, t, n) {
	let r = Object.keys(t);
	if (r.length !== Object.keys(e).length) return !0;
	for (let i = 0; i < r.length; i++) {
		let a = r[i];
		if (Ai(t, e, a) && !wi(n, a)) return !0;
	}
	return !1;
}
function Ai(e, t, n) {
	let r = e[n], i = t[n];
	return n === "style" && b(r) && b(i) ? !_e(r, i) : r !== i;
}
function ji({ vnode: e, parent: t, suspense: n }, r) {
	for (; t;) {
		let n = t.subTree;
		if (n.suspense && n.suspense.activeBranch === e && (n.suspense.vnode.el = n.el = r, e = n), n === e) (e = t.vnode).el = r, t = t.parent;
		else break;
	}
	n && n.activeBranch === e && (n.vnode.el = r);
}
var Mi = {}, Ni = () => Object.create(Mi), Pi = (e) => Object.getPrototypeOf(e) === Mi;
function Fi(e, t, n, r = !1) {
	let i = {}, a = Ni();
	e.propsDefaults = /* @__PURE__ */ Object.create(null), Li(e, t, i, a);
	for (let t in e.propsOptions[0]) t in i || (i[t] = void 0);
	n ? e.props = r ? i : /* @__PURE__ */ Pt(i) : e.type.props ? e.props = i : e.props = a, e.attrs = a;
}
function Ii(e, t, n, r) {
	let { props: i, attrs: a, vnode: { patchFlag: o } } = e, s = /* @__PURE__ */ L(i), [c] = e.propsOptions, l = !1;
	if ((r || o > 0) && !(o & 16)) {
		if (o & 8) {
			let n = e.vnode.dynamicProps;
			for (let r = 0; r < n.length; r++) {
				let o = n[r];
				if (wi(e.emitsOptions, o)) continue;
				let u = t[o];
				if (c) if (f(a, o)) u !== a[o] && (a[o] = u, l = !0);
				else {
					let t = k(o);
					i[t] = Ri(c, s, t, u, e, !1);
				}
				else u !== a[o] && (a[o] = u, l = !0);
			}
		}
	} else {
		Li(e, t, i, a) && (l = !0);
		let r;
		for (let a in s) (!t || !f(t, a) && ((r = j(a)) === a || !f(t, r))) && (c ? n && (n[a] !== void 0 || n[r] !== void 0) && (i[a] = Ri(c, s, a, void 0, e, !0)) : delete i[a]);
		if (a !== s) for (let e in a) (!t || !f(t, e)) && (delete a[e], l = !0);
	}
	l && $e(e.attrs, "set", "");
}
function Li(e, t, n, i) {
	let [a, o] = e.propsOptions, s = !1, c;
	if (t) for (let r in t) {
		if (D(r)) continue;
		let l = t[r], u;
		a && f(a, u = k(r)) ? !o || !o.includes(u) ? n[u] = l : (c ||= {})[u] = l : wi(e.emitsOptions, r) || (!(r in i) || l !== i[r]) && (i[r] = l, s = !0);
	}
	if (o) {
		let t = /* @__PURE__ */ L(n), i = c || r;
		for (let r = 0; r < o.length; r++) {
			let s = o[r];
			n[s] = Ri(a, t, s, i[s], e, !f(i, s));
		}
	}
	return s;
}
function Ri(e, t, n, r, i, a) {
	let o = e[n];
	if (o != null) {
		let e = f(o, "default");
		if (e && r === void 0) {
			let e = o.default;
			if (o.type !== Function && !o.skipFactory && _(e)) {
				let { propsDefaults: a } = i;
				if (n in a) r = a[n];
				else {
					let o = La(i);
					r = a[n] = e.call(null, t), o();
				}
			} else r = e;
			i.ce && i.ce._setProp(n, r);
		}
		o[0] && (a && !e ? r = !1 : o[1] && (r === "" || r === j(n)) && (r = !0));
	}
	return r;
}
var zi = /* @__PURE__ */ new WeakMap();
function Bi(e, t, n = !1) {
	let a = n ? zi : t.propsCache, o = a.get(e);
	if (o) return o;
	let s = e.props, c = {}, u = [], d = !1;
	if (!_(e)) {
		let r = (e) => {
			d = !0;
			let [n, r] = Bi(e, t, !0);
			l(c, n), r && u.push(...r);
		};
		!n && t.mixins.length && t.mixins.forEach(r), e.extends && r(e.extends), e.mixins && e.mixins.forEach(r);
	}
	if (!s && !d) return b(e) && a.set(e, i), i;
	if (p(s)) for (let e = 0; e < s.length; e++) {
		let t = k(s[e]);
		Vi(t) && (c[t] = r);
	}
	else if (s) for (let e in s) {
		let t = k(e);
		if (Vi(t)) {
			let n = s[e], r = c[t] = p(n) || _(n) ? { type: n } : l({}, n), i = r.type, a = !1, o = !0;
			if (p(i)) for (let e = 0; e < i.length; ++e) {
				let t = i[e], n = _(t) && t.name;
				if (n === "Boolean") {
					a = !0;
					break;
				} else n === "String" && (o = !1);
			}
			else a = _(i) && i.name === "Boolean";
			r[0] = a, r[1] = o, (a || f(r, "default")) && u.push(t);
		}
	}
	let m = [c, u];
	return b(e) && a.set(e, m), m;
}
function Vi(e) {
	return e[0] !== "$" && !D(e);
}
var Hi = (e) => e === "_" || e === "_ctx" || e === "$stable", Ui = (e) => p(e) ? e.map(Ta) : [Ta(e)], Wi = (e, t, n) => {
	if (t._n) return t;
	let r = An((...e) => Ui(t(...e)), n);
	return r._c = !1, r;
}, Gi = (e, t, n) => {
	let r = e._ctx;
	for (let n in e) {
		if (Hi(n)) continue;
		let i = e[n];
		if (_(i)) t[n] = Wi(n, i, r);
		else if (i != null) {
			let e = Ui(i);
			t[n] = () => e;
		}
	}
}, Ki = (e, t) => {
	let n = Ui(t);
	e.slots.default = () => n;
}, qi = (e, t, n) => {
	for (let r in t) (n || !Hi(r)) && (e[r] = t[r]);
}, Ji = (e, t, n) => {
	let r = e.slots = Ni();
	if (e.vnode.shapeFlag & 32) {
		let e = t._;
		e ? (qi(r, t, n), n && re(r, "_", e, !0)) : Gi(t, r);
	} else t && Ki(e, t);
}, Yi = (e, t, n) => {
	let { vnode: i, slots: a } = e, o = !0, s = r;
	if (i.shapeFlag & 32) {
		let e = t._;
		e ? n && e === 1 ? o = !1 : qi(a, t, n) : (o = !t.$stable, Gi(t, a)), s = t;
	} else t && (Ki(e, t), s = { default: 1 });
	if (o) for (let e in a) !Hi(e) && s[e] == null && delete a[e];
}, Xi = ca;
function Zi(e) {
	return Qi(e);
}
function Qi(e, t) {
	let n = se();
	n.__VUE__ = !0;
	let { insert: o, remove: s, patchProp: c, createElement: l, createText: u, createComment: d, setText: f, setElementText: p, parentNode: m, nextSibling: h, setScopeId: g = a, insertStaticContent: _ } = e, v = (e, t, n, r = null, i = null, a = null, o = void 0, s = null, c = !!t.dynamicChildren) => {
		if (e === t) return;
		e && !ya(e, t) && (r = me(e), ue(e, i, a, !0), e = null), t.patchFlag === -2 && (c = !1, t.dynamicChildren = null);
		let { type: l, ref: u, shapeFlag: d } = t;
		switch (l) {
			case la:
				y(e, t, n, r);
				break;
			case ua:
				b(e, t, n, r);
				break;
			case da:
				e ?? x(t, n, r, o);
				break;
			case H:
				j(e, t, n, r, i, a, o, s, c);
				break;
			default: d & 1 ? w(e, t, n, r, i, a, o, s, c) : d & 6 ? M(e, t, n, r, i, a, o, s, c) : (d & 64 || d & 128) && l.process(e, t, n, r, i, a, o, s, c, _e);
		}
		u != null && i ? xr(u, e && e.ref, a, t || e, !t) : u == null && e && e.ref != null && xr(e.ref, null, a, e, !0);
	}, y = (e, t, n, r) => {
		if (e == null) o(t.el = u(t.children), n, r);
		else {
			let n = t.el = e.el;
			t.children !== e.children && f(n, t.children);
		}
	}, b = (e, t, n, r) => {
		e == null ? o(t.el = d(t.children || ""), n, r) : t.el = e.el;
	}, x = (e, t, n, r) => {
		[e.el, e.anchor] = _(e.children, t, n, r, e.el, e.anchor);
	}, S = ({ el: e, anchor: t }, n, r) => {
		let i;
		for (; e && e !== t;) i = h(e), o(e, n, r), e = i;
		o(t, n, r);
	}, C = ({ el: e, anchor: t }) => {
		let n;
		for (; e && e !== t;) n = h(e), s(e), e = n;
		s(t);
	}, w = (e, t, n, r, i, a, o, s, c) => {
		if (t.type === "svg" ? o = "svg" : t.type === "math" && (o = "mathml"), e == null) T(t, n, r, i, a, o, s, c);
		else {
			let n = e.el && e.el._isVueCE ? e.el : null;
			try {
				n && n._beginPatch(), ee(e, t, i, a, o, s, c);
			} finally {
				n && n._endPatch();
			}
		}
	}, T = (e, t, n, r, i, a, s, u) => {
		let d, f, { props: m, shapeFlag: h, transition: g, dirs: _ } = e;
		if (d = e.el = l(e.type, a, m && m.is, m), h & 8 ? p(d, e.children) : h & 16 && O(e.children, d, null, r, i, $i(e, a), s, u), _ && jn(e, null, r, "created"), E(d, e, e.scopeId, s, r), m) {
			for (let e in m) e !== "value" && !D(e) && c(d, e, null, m[e], a, r);
			"value" in m && c(d, "value", null, m.value, a), (f = m.onVnodeBeforeMount) && ka(f, r, e);
		}
		_ && jn(e, null, r, "beforeMount");
		let v = ta(i, g);
		v && g.beforeEnter(d), o(d, t, n), ((f = m && m.onVnodeMounted) || v || _) && Xi(() => {
			try {
				f && ka(f, r, e), v && g.enter(d), _ && jn(e, null, r, "mounted");
			} finally {}
		}, i);
	}, E = (e, t, n, r, i) => {
		if (n && g(e, n), r) for (let t = 0; t < r.length; t++) g(e, r[t]);
		if (i) {
			let n = i.subTree;
			if (t === n || sa(n.type) && (n.ssContent === t || n.ssFallback === t)) {
				let t = i.vnode;
				E(e, t, t.scopeId, t.slotScopeIds, i.parent);
			}
		}
	}, O = (e, t, n, r, i, a, o, s, c = 0) => {
		for (let l = c; l < e.length; l++) v(null, e[l] = s ? Ea(e[l]) : Ta(e[l]), t, n, r, i, a, o, s);
	}, ee = (e, t, n, i, a, o, s) => {
		let l = t.el = e.el, { patchFlag: u, dynamicChildren: d, dirs: f } = t;
		u |= e.patchFlag & 16;
		let m = e.props || r, h = t.props || r, g;
		if (n && ea(n, !1), (g = h.onVnodeBeforeUpdate) && ka(g, n, t, e), f && jn(t, e, n, "beforeUpdate"), n && ea(n, !0), (m.innerHTML && h.innerHTML == null || m.textContent && h.textContent == null) && p(l, ""), d ? k(e.dynamicChildren, d, l, n, i, $i(t, a), o) : s || ae(e, t, l, null, n, i, $i(t, a), o, !1), u > 0) {
			if (u & 16) A(l, m, h, n, a);
			else if (u & 2 && m.class !== h.class && c(l, "class", null, h.class, a), u & 4 && c(l, "style", m.style, h.style, a), u & 8) {
				let e = t.dynamicProps;
				for (let t = 0; t < e.length; t++) {
					let r = e[t], i = m[r], o = h[r];
					(o !== i || r === "value") && c(l, r, i, o, a, n);
				}
			}
			u & 1 && e.children !== t.children && p(l, t.children);
		} else !s && d == null && A(l, m, h, n, a);
		((g = h.onVnodeUpdated) || f) && Xi(() => {
			g && ka(g, n, t, e), f && jn(t, e, n, "updated");
		}, i);
	}, k = (e, t, n, r, i, a, o) => {
		for (let s = 0; s < t.length; s++) {
			let c = e[s], l = t[s];
			v(c, l, c.el && (c.type === H || !ya(c, l) || c.shapeFlag & 198) ? m(c.el) : n, null, r, i, a, o, !0);
		}
	}, A = (e, t, n, i, a) => {
		if (t !== n) {
			if (t !== r) for (let r in t) !D(r) && !(r in n) && c(e, r, t[r], null, a, i);
			for (let r in n) {
				if (D(r)) continue;
				let o = n[r], s = t[r];
				o !== s && r !== "value" && c(e, r, s, o, a, i);
			}
			"value" in n && c(e, "value", t.value, n.value, a);
		}
	}, j = (e, t, n, r, i, a, s, c, l) => {
		let d = t.el = e ? e.el : u(""), f = t.anchor = e ? e.anchor : u(""), { patchFlag: p, dynamicChildren: m, slotScopeIds: h } = t;
		h && (c = c ? c.concat(h) : h), e == null ? (o(d, n, r), o(f, n, r), O(t.children || [], n, f, i, a, s, c, l)) : p > 0 && p & 64 && m && e.dynamicChildren && e.dynamicChildren.length === m.length ? (k(e.dynamicChildren, m, n, i, a, s, c), (t.key != null || i && t === i.subTree) && na(e, t, !0)) : ae(e, t, n, f, i, a, s, c, l);
	}, M = (e, t, n, r, i, a, o, s, c) => {
		t.slotScopeIds = s, e == null ? t.shapeFlag & 512 ? i.ctx.activate(t, n, r, o, c) : te(t, n, r, i, a, o, c) : N(e, t, c);
	}, te = (e, t, n, r, i, a, o) => {
		let s = e.component = Ma(e, r, i);
		if (wr(e) && (s.ctx.renderer = _e), Va(s, !1, o), s.asyncDep) {
			if (i && i.registerDep(s, re, o), !e.el) {
				let r = s.subTree = q(ua);
				b(null, r, t, n), e.placeholder = r.el;
			}
		} else re(s, e, t, n, i, a, o);
	}, N = (e, t, n) => {
		let r = t.component = e.component;
		if (Oi(e, t, n)) if (r.asyncDep && !r.asyncResolved) {
			ie(r, t, n);
			return;
		} else r.next = t, r.update();
		else t.el = e.el, r.vnode = t;
	}, re = (e, t, n, r, i, a, o) => {
		let s = () => {
			if (e.isMounted) {
				let { next: t, bu: n, u: r, parent: s, vnode: c } = e;
				{
					let n = ia(e);
					if (n) {
						t && (t.el = c.el, ie(e, t, o)), n.asyncDep.then(() => {
							Xi(() => {
								e.isUnmounted || l();
							}, i);
						});
						return;
					}
				}
				let u = t, d;
				ea(e, !1), t ? (t.el = c.el, ie(e, t, o)) : t = c, n && ne(n), (d = t.props && t.props.onVnodeBeforeUpdate) && ka(d, s, t, c), ea(e, !0);
				let f = Ti(e), p = e.subTree;
				e.subTree = f, v(p, f, m(p.el), me(p), e, i, a), t.el = f.el, u === null && ji(e, f.el), r && Xi(r, i), (d = t.props && t.props.onVnodeUpdated) && Xi(() => ka(d, s, t, c), i);
			} else {
				let o, { el: s, props: c } = t, { bm: l, m: u, parent: d, root: f, type: p } = e, m = Cr(t);
				if (ea(e, !1), l && ne(l), !m && (o = c && c.onVnodeBeforeMount) && ka(o, d, t), ea(e, !0), s && ye) {
					let t = () => {
						e.subTree = Ti(e), ye(s, e.subTree, e, i, null);
					};
					m && p.__asyncHydrate ? p.__asyncHydrate(s, e, t) : t();
				} else {
					f.ce && f.ce._hasShadowRoot() && f.ce._injectChildStyle(p, e.parent ? e.parent.type : void 0);
					let o = e.subTree = Ti(e);
					v(null, o, n, r, e, i, a), t.el = o.el;
				}
				if (u && Xi(u, i), !m && (o = c && c.onVnodeMounted)) {
					let e = t;
					Xi(() => ka(o, d, e), i);
				}
				(t.shapeFlag & 256 || d && Cr(d.vnode) && d.vnode.shapeFlag & 256) && e.a && Xi(e.a, i), e.isMounted = !0, t = n = r = null;
			}
		};
		e.scope.on();
		let c = e.effect = new Ee(s);
		e.scope.off();
		let l = e.update = c.run.bind(c), u = e.job = c.runIfDirty.bind(c);
		u.i = e, u.id = e.uid, c.scheduler = () => bn(u), ea(e, !0), l();
	}, ie = (e, t, n) => {
		t.component = e;
		let r = e.vnode.props;
		e.vnode = t, e.next = null, Ii(e, t.props, r, n), Yi(e, t.children, n), Ve(), Cn(e), He();
	}, ae = (e, t, n, r, i, a, o, s, c = !1) => {
		let l = e && e.children, u = e ? e.shapeFlag : 0, d = t.children, { patchFlag: f, shapeFlag: m } = t;
		if (f > 0) {
			if (f & 128) {
				ce(l, d, n, r, i, a, o, s, c);
				return;
			} else if (f & 256) {
				oe(l, d, n, r, i, a, o, s, c);
				return;
			}
		}
		m & 8 ? (u & 16 && pe(l, i, a), d !== l && p(n, d)) : u & 16 ? m & 16 ? ce(l, d, n, r, i, a, o, s, c) : pe(l, i, a, !0) : (u & 8 && p(n, ""), m & 16 && O(d, n, r, i, a, o, s, c));
	}, oe = (e, t, n, r, a, o, s, c, l) => {
		e ||= i, t ||= i;
		let u = e.length, d = t.length, f = Math.min(u, d), p;
		for (p = 0; p < f; p++) {
			let r = t[p] = l ? Ea(t[p]) : Ta(t[p]);
			v(e[p], r, n, null, a, o, s, c, l);
		}
		u > d ? pe(e, a, o, !0, !1, f) : O(t, n, r, a, o, s, c, l, f);
	}, ce = (e, t, n, r, a, o, s, c, l) => {
		let u = 0, d = t.length, f = e.length - 1, p = d - 1;
		for (; u <= f && u <= p;) {
			let r = e[u], i = t[u] = l ? Ea(t[u]) : Ta(t[u]);
			if (ya(r, i)) v(r, i, n, null, a, o, s, c, l);
			else break;
			u++;
		}
		for (; u <= f && u <= p;) {
			let r = e[f], i = t[p] = l ? Ea(t[p]) : Ta(t[p]);
			if (ya(r, i)) v(r, i, n, null, a, o, s, c, l);
			else break;
			f--, p--;
		}
		if (u > f) {
			if (u <= p) {
				let e = p + 1, i = e < d ? t[e].el : r;
				for (; u <= p;) v(null, t[u] = l ? Ea(t[u]) : Ta(t[u]), n, i, a, o, s, c, l), u++;
			}
		} else if (u > p) for (; u <= f;) ue(e[u], a, o, !0), u++;
		else {
			let m = u, h = u, g = /* @__PURE__ */ new Map();
			for (u = h; u <= p; u++) {
				let e = t[u] = l ? Ea(t[u]) : Ta(t[u]);
				e.key != null && g.set(e.key, u);
			}
			let _, y = 0, b = p - h + 1, x = !1, S = 0, C = Array(b);
			for (u = 0; u < b; u++) C[u] = 0;
			for (u = m; u <= f; u++) {
				let r = e[u];
				if (y >= b) {
					ue(r, a, o, !0);
					continue;
				}
				let i;
				if (r.key != null) i = g.get(r.key);
				else for (_ = h; _ <= p; _++) if (C[_ - h] === 0 && ya(r, t[_])) {
					i = _;
					break;
				}
				i === void 0 ? ue(r, a, o, !0) : (C[i - h] = u + 1, i >= S ? S = i : x = !0, v(r, t[i], n, null, a, o, s, c, l), y++);
			}
			let w = x ? ra(C) : i;
			for (_ = w.length - 1, u = b - 1; u >= 0; u--) {
				let e = h + u, i = t[e], f = t[e + 1], p = e + 1 < d ? f.el || oa(f) : r;
				C[u] === 0 ? v(null, i, n, p, a, o, s, c, l) : x && (_ < 0 || u !== w[_] ? le(i, n, p, 2) : _--);
			}
		}
	}, le = (e, t, n, r, i = null) => {
		let { el: a, type: c, transition: l, children: u, shapeFlag: d } = e;
		if (d & 6) {
			le(e.component.subTree, t, n, r);
			return;
		}
		if (d & 128) {
			e.suspense.move(t, n, r);
			return;
		}
		if (d & 64) {
			c.move(e, t, n, _e);
			return;
		}
		if (c === H) {
			o(a, t, n);
			for (let e = 0; e < u.length; e++) le(u[e], t, n, r);
			o(e.anchor, t, n);
			return;
		}
		if (c === da) {
			S(e, t, n);
			return;
		}
		if (r !== 2 && d & 1 && l) if (r === 0) l.persisted && !a[tr] ? o(a, t, n) : (l.beforeEnter(a), o(a, t, n), Xi(() => l.enter(a), i));
		else {
			let { leave: r, delayLeave: i, afterLeave: c } = l, u = () => {
				e.ctx.isUnmounted ? s(a) : o(a, t, n);
			}, d = () => {
				let e = a._isLeaving || !!a[tr];
				a._isLeaving && a[tr](!0), l.persisted && !e ? u() : r(a, () => {
					u(), c && c();
				});
			};
			i ? i(a, u, d) : d();
		}
		else o(a, t, n);
	}, ue = (e, t, n, r = !1, i = !1) => {
		let { type: a, props: o, ref: s, children: c, dynamicChildren: l, shapeFlag: u, patchFlag: d, dirs: f, cacheIndex: p, memo: m } = e;
		if (d === -2 && (i = !1), s != null && (Ve(), xr(s, null, n, e, !0), He()), p != null && (t.renderCache[p] = void 0), u & 256) {
			t.ctx.deactivate(e);
			return;
		}
		let h = u & 1 && f, g = !Cr(e), _;
		if (g && (_ = o && o.onVnodeBeforeUnmount) && ka(_, t, e), u & 6) P(e.component, n, r);
		else {
			if (u & 128) {
				e.suspense.unmount(n, r);
				return;
			}
			h && jn(e, null, t, "beforeUnmount"), u & 64 ? e.type.remove(e, t, n, _e, r) : l && !l.hasOnce && (a !== H || d > 0 && d & 64) ? pe(l, t, n, !1, !0) : (a === H && d & 384 || !i && u & 16) && pe(c, t, n), r && de(e);
		}
		let v = m != null && p == null;
		(g && (_ = o && o.onVnodeUnmounted) || h || v) && Xi(() => {
			_ && ka(_, t, e), h && jn(e, null, t, "unmounted"), v && (e.el = null);
		}, n);
	}, de = (e) => {
		let { type: t, el: n, anchor: r, transition: i } = e;
		if (t === H) {
			fe(n, r);
			return;
		}
		if (t === da) {
			C(e);
			return;
		}
		let a = () => {
			s(n), i && !i.persisted && i.afterLeave && i.afterLeave();
		};
		if (e.shapeFlag & 1 && i && !i.persisted) {
			let { leave: t, delayLeave: r } = i, o = () => t(n, a);
			r ? r(e.el, a, o) : o();
		} else a();
	}, fe = (e, t) => {
		let n;
		for (; e !== t;) n = h(e), s(e), e = n;
		s(t);
	}, P = (e, t, n) => {
		let { bum: r, scope: i, job: a, subTree: o, um: s, m: c, a: l } = e;
		aa(c), aa(l), r && ne(r), i.stop(), a && (a.flags |= 8, ue(o, e, t, n)), s && Xi(s, t), Xi(() => {
			e.isUnmounted = !0;
		}, t);
	}, pe = (e, t, n, r = !1, i = !1, a = 0) => {
		for (let o = a; o < e.length; o++) ue(e[o], t, n, r, i);
	}, me = (e) => {
		if (e.shapeFlag & 6) return me(e.component.subTree);
		if (e.shapeFlag & 128) return e.suspense.next();
		let t = h(e.anchor || e.el), n = t && t[Hn];
		return n ? h(n) : t;
	}, he = !1, ge = (e, t, n) => {
		let r;
		e == null ? t._vnode && (ue(t._vnode, null, null, !0), r = t._vnode.component) : v(t._vnode || null, e, t, null, null, null, n), t._vnode = e, he ||= (he = !0, Cn(r), wn(), !1);
	}, _e = {
		p: v,
		um: ue,
		m: le,
		r: de,
		mt: te,
		mc: O,
		pc: ae,
		pbc: k,
		n: me,
		o: e
	}, ve, ye;
	return t && ([ve, ye] = t(_e)), {
		render: ge,
		hydrate: ve,
		createApp: _i(ge, ve)
	};
}
function $i({ type: e, props: t }, n) {
	return n === "svg" && e === "foreignObject" || n === "mathml" && e === "annotation-xml" && t && t.encoding && t.encoding.includes("html") ? void 0 : n;
}
function ea({ effect: e, job: t }, n) {
	n ? (e.flags |= 32, t.flags |= 4) : (e.flags &= -33, t.flags &= -5);
}
function ta(e, t) {
	return (!e || e && !e.pendingBranch) && t && !t.persisted;
}
function na(e, t, n = !1) {
	let r = e.children, i = t.children;
	if (p(r) && p(i)) for (let e = 0; e < r.length; e++) {
		let t = r[e], a = i[e];
		a.shapeFlag & 1 && !a.dynamicChildren && ((a.patchFlag <= 0 || a.patchFlag === 32) && (a = i[e] = Ea(i[e]), a.el = t.el), !n && a.patchFlag !== -2 && na(t, a)), a.type === la && (a.patchFlag === -1 && (a = i[e] = Ea(a)), a.el = t.el), a.type === ua && !a.el && (a.el = t.el);
	}
}
function ra(e) {
	let t = e.slice(), n = [0], r, i, a, o, s, c = e.length;
	for (r = 0; r < c; r++) {
		let c = e[r];
		if (c !== 0) {
			if (i = n[n.length - 1], e[i] < c) {
				t[r] = i, n.push(r);
				continue;
			}
			for (a = 0, o = n.length - 1; a < o;) s = a + o >> 1, e[n[s]] < c ? a = s + 1 : o = s;
			c < e[n[a]] && (a > 0 && (t[r] = n[a - 1]), n[a] = r);
		}
	}
	for (a = n.length, o = n[a - 1]; a-- > 0;) n[a] = o, o = t[o];
	return n;
}
function ia(e) {
	let t = e.subTree.component;
	if (t) return t.asyncDep && !t.asyncResolved ? t : ia(t);
}
function aa(e) {
	if (e) for (let t = 0; t < e.length; t++) e[t].flags |= 8;
}
function oa(e) {
	if (e.placeholder) return e.placeholder;
	let t = e.component;
	return t ? oa(t.subTree) : null;
}
var sa = (e) => e.__isSuspense;
function ca(e, t) {
	t && t.pendingBranch ? p(e) ? t.effects.push(...e) : t.effects.push(e) : Sn(e);
}
var H = /* @__PURE__ */ Symbol.for("v-fgt"), la = /* @__PURE__ */ Symbol.for("v-txt"), ua = /* @__PURE__ */ Symbol.for("v-cmt"), da = /* @__PURE__ */ Symbol.for("v-stc"), fa = [], pa = null;
function U(e = !1) {
	fa.push(pa = e ? null : []);
}
function ma() {
	fa.pop(), pa = fa[fa.length - 1] || null;
}
var ha = 1;
function ga(e, t = !1) {
	ha += e, e < 0 && pa && t && (pa.hasOnce = !0);
}
function _a(e) {
	return e.dynamicChildren = ha > 0 ? pa || i : null, ma(), ha > 0 && pa && pa.push(e), e;
}
function W(e, t, n, r, i, a) {
	return _a(K(e, t, n, r, i, a, !0));
}
function G(e, t, n, r, i) {
	return _a(q(e, t, n, r, i, !0));
}
function va(e) {
	return e ? e.__v_isVNode === !0 : !1;
}
function ya(e, t) {
	return e.type === t.type && e.key === t.key;
}
var ba = ({ key: e }) => e ?? null, xa = ({ ref: e, ref_key: t, ref_for: n }) => (typeof e == "number" && (e = "" + e), e == null ? null : v(e) || /* @__PURE__ */ Wt(e) || _(e) ? {
	i: Dn,
	r: e,
	k: t,
	f: !!n
} : e);
function K(e, t = null, n = null, r = 0, i = null, a = e === H ? 0 : 1, o = !1, s = !1) {
	let c = {
		__v_isVNode: !0,
		__v_skip: !0,
		type: e,
		props: t,
		key: t && ba(t),
		ref: t && xa(t),
		scopeId: On,
		slotScopeIds: null,
		children: n,
		component: null,
		suspense: null,
		ssContent: null,
		ssFallback: null,
		dirs: null,
		transition: null,
		el: null,
		anchor: null,
		target: null,
		targetStart: null,
		targetAnchor: null,
		staticCount: 0,
		shapeFlag: a,
		patchFlag: r,
		dynamicProps: i,
		dynamicChildren: null,
		appContext: null,
		ctx: Dn
	};
	return s ? (Da(c, n), a & 128 && e.normalize(c)) : n && (c.shapeFlag |= v(n) ? 8 : 16), ha > 0 && !o && pa && (c.patchFlag > 0 || a & 6) && c.patchFlag !== 32 && pa.push(c), c;
}
var q = Sa;
function Sa(e, t = null, n = null, r = 0, i = null, a = !1) {
	if ((!e || e === Hr) && (e = ua), va(e)) {
		let r = wa(e, t, !0);
		return n && Da(r, n), ha > 0 && !a && pa && (r.shapeFlag & 6 ? pa[pa.indexOf(e)] = r : pa.push(r)), r.patchFlag = -2, r;
	}
	if (Za(e) && (e = e.__vccOpts), t) {
		t = Ca(t);
		let { class: e, style: n } = t;
		e && !v(e) && (t.class = P(e)), b(n) && (/* @__PURE__ */ Bt(n) && !p(n) && (n = l({}, n)), t.style = ce(n));
	}
	let o = v(e) ? 1 : sa(e) ? 128 : Un(e) ? 64 : b(e) ? 4 : _(e) ? 2 : 0;
	return K(e, t, n, r, i, o, a, !0);
}
function Ca(e) {
	return e ? /* @__PURE__ */ Bt(e) || Pi(e) ? l({}, e) : e : null;
}
function wa(e, t, n = !1, r = !1) {
	let { props: i, ref: a, patchFlag: o, children: s, transition: c } = e, l = t ? Oa(i || {}, t) : i, u = {
		__v_isVNode: !0,
		__v_skip: !0,
		type: e.type,
		props: l,
		key: l && ba(l),
		ref: t && t.ref ? n && a ? p(a) ? a.concat(xa(t)) : [a, xa(t)] : xa(t) : a,
		scopeId: e.scopeId,
		slotScopeIds: e.slotScopeIds,
		children: s,
		target: e.target,
		targetStart: e.targetStart,
		targetAnchor: e.targetAnchor,
		staticCount: e.staticCount,
		shapeFlag: e.shapeFlag,
		patchFlag: t && e.type !== H ? o === -1 ? 16 : o | 16 : o,
		dynamicProps: e.dynamicProps,
		dynamicChildren: e.dynamicChildren,
		appContext: e.appContext,
		dirs: e.dirs,
		transition: c,
		component: e.component,
		suspense: e.suspense,
		ssContent: e.ssContent && wa(e.ssContent),
		ssFallback: e.ssFallback && wa(e.ssFallback),
		placeholder: e.placeholder,
		el: e.el,
		anchor: e.anchor,
		ctx: e.ctx,
		ce: e.ce
	};
	return c && r && mr(u, c.clone(u)), u;
}
function J(e = " ", t = 0) {
	return q(la, null, e, t);
}
function Y(e = "", t = !1) {
	return t ? (U(), G(ua, null, e)) : q(ua, null, e);
}
function Ta(e) {
	return e == null || typeof e == "boolean" ? q(ua) : p(e) ? q(H, null, e.slice()) : va(e) ? Ea(e) : q(la, null, String(e));
}
function Ea(e) {
	return e.el === null && e.patchFlag !== -1 || e.memo ? e : wa(e);
}
function Da(e, t) {
	let n = 0, { shapeFlag: r } = e;
	if (t == null) t = null;
	else if (p(t)) n = 16;
	else if (typeof t == "object") if (r & 65) {
		let n = t.default;
		n && (n._c && (n._d = !1), Da(e, n()), n._c && (n._d = !0));
		return;
	} else {
		n = 32;
		let r = t._;
		!r && !Pi(t) ? t._ctx = Dn : r === 3 && Dn && (Dn.slots._ === 1 ? t._ = 1 : (t._ = 2, e.patchFlag |= 1024));
	}
	else _(t) ? (t = {
		default: t,
		_ctx: Dn
	}, n = 32) : (t = String(t), r & 64 ? (n = 16, t = [J(t)]) : n = 8);
	e.children = t, e.shapeFlag |= n;
}
function Oa(...e) {
	let t = {};
	for (let n = 0; n < e.length; n++) {
		let r = e[n];
		for (let e in r) if (e === "class") t.class !== r.class && (t.class = P([t.class, r.class]));
		else if (e === "style") t.style = ce([t.style, r.style]);
		else if (s(e)) {
			let n = t[e], i = r[e];
			i && n !== i && !(p(n) && n.includes(i)) ? t[e] = n ? [].concat(n, i) : i : i == null && n == null && !c(e) && (t[e] = i);
		} else e !== "" && (t[e] = r[e]);
	}
	return t;
}
function ka(e, t, n, r = null) {
	cn(e, t, 7, [n, r]);
}
var Aa = hi(), ja = 0;
function Ma(e, t, n) {
	let i = e.type, a = (t ? t.appContext : e.appContext) || Aa, o = {
		uid: ja++,
		vnode: e,
		type: i,
		parent: t,
		appContext: a,
		root: null,
		next: null,
		subTree: null,
		effect: null,
		update: null,
		job: null,
		scope: new Ce(!0),
		render: null,
		proxy: null,
		exposed: null,
		exposeProxy: null,
		withProxy: null,
		provides: t ? t.provides : Object.create(a.provides),
		ids: t ? t.ids : [
			"",
			0,
			0
		],
		accessCache: null,
		renderCache: [],
		components: null,
		directives: null,
		propsOptions: Bi(i, a),
		emitsOptions: Ci(i, a),
		emit: null,
		emitted: null,
		propsDefaults: r,
		inheritAttrs: i.inheritAttrs,
		ctx: r,
		data: r,
		props: r,
		attrs: r,
		slots: r,
		refs: r,
		setupState: r,
		setupContext: null,
		suspense: n,
		suspenseId: n ? n.pendingId : 0,
		asyncDep: null,
		asyncResolved: !1,
		isMounted: !1,
		isUnmounted: !1,
		isDeactivated: !1,
		bc: null,
		c: null,
		bm: null,
		m: null,
		bu: null,
		u: null,
		um: null,
		bum: null,
		da: null,
		a: null,
		rtg: null,
		rtc: null,
		ec: null,
		sp: null
	};
	return o.ctx = { _: o }, o.root = t ? t.root : o, o.emit = xi.bind(null, o), e.ce && e.ce(o), o;
}
var Na = null, Pa = () => Na || Dn, Fa, Ia;
{
	let e = se(), t = (t, n) => {
		let r;
		return (r = e[t]) || (r = e[t] = []), r.push(n), (e) => {
			r.length > 1 ? r.forEach((t) => t(e)) : r[0](e);
		};
	};
	Fa = t("__VUE_INSTANCE_SETTERS__", (e) => Na = e), Ia = t("__VUE_SSR_SETTERS__", (e) => Ba = e);
}
var La = (e) => {
	let t = Na;
	return Fa(e), e.scope.on(), () => {
		e.scope.off(), Fa(t);
	};
}, Ra = () => {
	Na && Na.scope.off(), Fa(null);
};
function za(e) {
	return e.vnode.shapeFlag & 4;
}
var Ba = !1;
function Va(e, t = !1, n = !1) {
	t && Ia(t);
	let { props: r, children: i } = e.vnode, a = za(e);
	Fi(e, r, a, t), Ji(e, i, n || t);
	let o = a ? Ha(e, t) : void 0;
	return t && Ia(!1), o;
}
function Ha(e, t) {
	let n = e.type;
	e.accessCache = /* @__PURE__ */ Object.create(null), e.proxy = new Proxy(e.ctx, Zr);
	let { setup: r } = n;
	if (r) {
		Ve();
		let n = e.setupContext = r.length > 1 ? Ja(e) : null, i = La(e), a = sn(r, e, 0, [e.props, n]), o = x(a);
		if (He(), i(), (o || e.sp) && !Cr(e) && vr(e), o) {
			if (a.then(Ra, Ra), t) return a.then((n) => {
				Ua(e, n, t);
			}).catch((t) => {
				ln(t, e, 0);
			});
			e.asyncDep = a;
		} else Ua(e, a, t);
	} else Ka(e, t);
}
function Ua(e, t, n) {
	_(t) ? e.type.__ssrInlineRender ? e.ssrRender = t : e.render = t : b(t) && (e.setupState = Yt(t)), Ka(e, n);
}
var Wa, Ga;
function Ka(e, t, n) {
	let r = e.type;
	if (!e.render) {
		if (!t && Wa && !r.render) {
			let t = r.template || ai(e).template;
			if (t) {
				let { isCustomElement: n, compilerOptions: i } = e.appContext.config, { delimiters: a, compilerOptions: o } = r;
				r.render = Wa(t, l(l({
					isCustomElement: n,
					delimiters: a
				}, i), o));
			}
		}
		e.render = r.render || a, Ga && Ga(e);
	}
	{
		let t = La(e);
		Ve();
		try {
			ti(e);
		} finally {
			He(), t();
		}
	}
}
var qa = { get(e, t) {
	return Qe(e, "get", ""), e[t];
} };
function Ja(e) {
	return {
		attrs: new Proxy(e.attrs, qa),
		slots: e.slots,
		emit: e.emit,
		expose: (t) => {
			e.exposed = t || {};
		}
	};
}
function Ya(e) {
	return e.exposed ? e.exposeProxy ||= new Proxy(Yt(Vt(e.exposed)), {
		get(t, n) {
			if (n in t) return t[n];
			if (n in Yr) return Yr[n](e);
		},
		has(e, t) {
			return t in e || t in Yr;
		}
	}) : e.proxy;
}
function Xa(e, t = !0) {
	return _(e) ? e.displayName || e.name : e.name || t && e.__name;
}
function Za(e) {
	return _(e) && "__vccOpts" in e;
}
var X = (e, t) => /* @__PURE__ */ $t(e, t, Ba);
function Qa(e, t, n) {
	try {
		ga(-1);
		let r = arguments.length;
		return r === 2 ? b(t) && !p(t) ? va(t) ? q(e, null, [t]) : q(e, t) : q(e, null, t) : (r > 3 ? n = Array.prototype.slice.call(arguments, 2) : r === 3 && va(n) && (n = [n]), q(e, t, n));
	} finally {
		ga(1);
	}
}
var $a = "3.5.38", eo = void 0, to = typeof window < "u" && window.trustedTypes;
if (to) try {
	eo = /* @__PURE__ */ to.createPolicy("vue", { createHTML: (e) => e });
} catch {}
var no = eo ? (e) => eo.createHTML(e) : (e) => e, ro = "http://www.w3.org/2000/svg", io = "http://www.w3.org/1998/Math/MathML", ao = typeof document < "u" ? document : null, oo = ao && /* @__PURE__ */ ao.createElement("template"), so = {
	insert: (e, t, n) => {
		t.insertBefore(e, n || null);
	},
	remove: (e) => {
		let t = e.parentNode;
		t && t.removeChild(e);
	},
	createElement: (e, t, n, r) => {
		let i = t === "svg" ? ao.createElementNS(ro, e) : t === "mathml" ? ao.createElementNS(io, e) : n ? ao.createElement(e, { is: n }) : ao.createElement(e);
		return e === "select" && r && r.multiple != null && i.setAttribute("multiple", r.multiple), i;
	},
	createText: (e) => ao.createTextNode(e),
	createComment: (e) => ao.createComment(e),
	setText: (e, t) => {
		e.nodeValue = t;
	},
	setElementText: (e, t) => {
		e.textContent = t;
	},
	parentNode: (e) => e.parentNode,
	nextSibling: (e) => e.nextSibling,
	querySelector: (e) => ao.querySelector(e),
	setScopeId(e, t) {
		e.setAttribute(t, "");
	},
	insertStaticContent(e, t, n, r, i, a) {
		let o = n ? n.previousSibling : t.lastChild;
		if (i && (i === a || i.nextSibling)) for (; t.insertBefore(i.cloneNode(!0), n), !(i === a || !(i = i.nextSibling)););
		else {
			oo.innerHTML = no(r === "svg" ? `<svg>${e}</svg>` : r === "mathml" ? `<math>${e}</math>` : e);
			let i = oo.content;
			if (r === "svg" || r === "mathml") {
				let e = i.firstChild;
				for (; e.firstChild;) i.appendChild(e.firstChild);
				i.removeChild(e);
			}
			t.insertBefore(i, n);
		}
		return [o ? o.nextSibling : t.firstChild, n ? n.previousSibling : t.lastChild];
	}
}, co = "transition", lo = "animation", uo = /* @__PURE__ */ Symbol("_vtc"), fo = {
	name: String,
	type: String,
	css: {
		type: Boolean,
		default: !0
	},
	duration: [
		String,
		Number,
		Object
	],
	enterFromClass: String,
	enterActiveClass: String,
	enterToClass: String,
	appearFromClass: String,
	appearActiveClass: String,
	appearToClass: String,
	leaveFromClass: String,
	leaveActiveClass: String,
	leaveToClass: String
}, po = /* @__PURE__ */ l({}, ar, fo), mo = /* @__PURE__ */ ((e) => (e.displayName = "Transition", e.props = po, e))((e, { slots: t }) => Qa(lr, _o(e), t)), ho = (e, t = []) => {
	p(e) ? e.forEach((e) => e(...t)) : e && e(...t);
}, go = (e) => e ? p(e) ? e.some((e) => e.length > 1) : e.length > 1 : !1;
function _o(e) {
	let t = {};
	for (let n in e) n in fo || (t[n] = e[n]);
	if (e.css === !1) return t;
	let { name: n = "v", type: r, duration: i, enterFromClass: a = `${n}-enter-from`, enterActiveClass: o = `${n}-enter-active`, enterToClass: s = `${n}-enter-to`, appearFromClass: c = a, appearActiveClass: u = o, appearToClass: d = s, leaveFromClass: f = `${n}-leave-from`, leaveActiveClass: p = `${n}-leave-active`, leaveToClass: m = `${n}-leave-to` } = e, h = vo(i), g = h && h[0], _ = h && h[1], { onBeforeEnter: v, onEnter: y, onEnterCancelled: b, onLeave: x, onLeaveCancelled: S, onBeforeAppear: C = v, onAppear: w = y, onAppearCancelled: T = b } = t, E = (e, t, n, r) => {
		e._enterCancelled = r, xo(e, t ? d : s), xo(e, t ? u : o), n && n();
	}, D = (e, t) => {
		e._isLeaving = !1, xo(e, f), xo(e, m), xo(e, p), t && t();
	}, O = (e) => (t, n) => {
		let i = e ? w : y, o = () => E(t, e, n);
		ho(i, [t, o]), So(() => {
			xo(t, e ? c : a), bo(t, e ? d : s), go(i) || wo(t, r, g, o);
		});
	};
	return l(t, {
		onBeforeEnter(e) {
			ho(v, [e]), bo(e, a), bo(e, o);
		},
		onBeforeAppear(e) {
			ho(C, [e]), bo(e, c), bo(e, u);
		},
		onEnter: O(!1),
		onAppear: O(!0),
		onLeave(e, t) {
			e._isLeaving = !0;
			let n = () => D(e, t);
			bo(e, f), e._enterCancelled ? (bo(e, p), Oo(e)) : (Oo(e), bo(e, p)), So(() => {
				e._isLeaving && (xo(e, f), bo(e, m), go(x) || wo(e, r, _, n));
			}), ho(x, [e, n]);
		},
		onEnterCancelled(e) {
			E(e, !1, void 0, !0), ho(b, [e]);
		},
		onAppearCancelled(e) {
			E(e, !0, void 0, !0), ho(T, [e]);
		},
		onLeaveCancelled(e) {
			D(e), ho(S, [e]);
		}
	});
}
function vo(e) {
	if (e == null) return null;
	if (b(e)) return [yo(e.enter), yo(e.leave)];
	{
		let t = yo(e);
		return [t, t];
	}
}
function yo(e) {
	return ae(e);
}
function bo(e, t) {
	t.split(/\s+/).forEach((t) => t && e.classList.add(t)), (e[uo] || (e[uo] = /* @__PURE__ */ new Set())).add(t);
}
function xo(e, t) {
	t.split(/\s+/).forEach((t) => t && e.classList.remove(t));
	let n = e[uo];
	n && (n.delete(t), n.size || (e[uo] = void 0));
}
function So(e) {
	requestAnimationFrame(() => {
		requestAnimationFrame(e);
	});
}
var Co = 0;
function wo(e, t, n, r) {
	let i = e._endId = ++Co, a = () => {
		i === e._endId && r();
	};
	if (n != null) return setTimeout(a, n);
	let { type: o, timeout: s, propCount: c } = To(e, t);
	if (!o) return r();
	let l = o + "end", u = 0, d = () => {
		e.removeEventListener(l, f), a();
	}, f = (t) => {
		t.target === e && ++u >= c && d();
	};
	setTimeout(() => {
		u < c && d();
	}, s + 1), e.addEventListener(l, f);
}
function To(e, t) {
	let n = window.getComputedStyle(e), r = (e) => (n[e] || "").split(", "), i = r(`${co}Delay`), a = r(`${co}Duration`), o = Eo(i, a), s = r(`${lo}Delay`), c = r(`${lo}Duration`), l = Eo(s, c), u = null, d = 0, f = 0;
	t === co ? o > 0 && (u = co, d = o, f = a.length) : t === lo ? l > 0 && (u = lo, d = l, f = c.length) : (d = Math.max(o, l), u = d > 0 ? o > l ? co : lo : null, f = u ? u === co ? a.length : c.length : 0);
	let p = u === co && /\b(?:transform|all)(?:,|$)/.test(r(`${co}Property`).toString());
	return {
		type: u,
		timeout: d,
		propCount: f,
		hasTransform: p
	};
}
function Eo(e, t) {
	for (; e.length < t.length;) e = e.concat(e);
	return Math.max(...t.map((t, n) => Do(t) + Do(e[n])));
}
function Do(e) {
	return e === "auto" ? 0 : Number(e.slice(0, -1).replace(",", ".")) * 1e3;
}
function Oo(e) {
	return (e ? e.ownerDocument : document).body.offsetHeight;
}
function ko(e, t, n) {
	let r = e[uo];
	r && (t = (t ? [t, ...r] : [...r]).join(" ")), t == null ? e.removeAttribute("class") : n ? e.setAttribute("class", t) : e.className = t;
}
var Ao = /* @__PURE__ */ Symbol("_vod"), jo = /* @__PURE__ */ Symbol("_vsh"), Mo = {
	name: "show",
	beforeMount(e, { value: t }, { transition: n }) {
		e[Ao] = e.style.display === "none" ? "" : e.style.display, n && t ? n.beforeEnter(e) : No(e, t);
	},
	mounted(e, { value: t }, { transition: n }) {
		n && t && n.enter(e);
	},
	updated(e, { value: t, oldValue: n }, { transition: r }) {
		!t != !n && (r ? t ? (r.beforeEnter(e), No(e, !0), r.enter(e)) : r.leave(e, () => {
			No(e, !1);
		}) : No(e, t));
	},
	beforeUnmount(e, { value: t }) {
		No(e, t);
	}
};
function No(e, t) {
	e.style.display = t ? e[Ao] : "none", e[jo] = !t;
}
var Po = /* @__PURE__ */ Symbol(""), Fo = /(?:^|;)\s*display\s*:/;
function Io(e, t, n) {
	let r = e.style, i = v(n), a = !1;
	if (n && !i) {
		if (t) if (v(t)) for (let e of t.split(";")) {
			let t = e.slice(0, e.indexOf(":")).trim();
			n[t] ?? Ro(r, t, "");
		}
		else for (let e in t) n[e] ?? Ro(r, e, "");
		for (let i in n) {
			i === "display" && (a = !0);
			let o = n[i];
			o == null ? Ro(r, i, "") : Ho(e, i, !v(t) && t ? t[i] : void 0, o) || Ro(r, i, o);
		}
	} else if (i) {
		if (t !== n) {
			let e = r[Po];
			e && (n += ";" + e), r.cssText = n, a = Fo.test(n);
		}
	} else t && e.removeAttribute("style");
	Ao in e && (e[Ao] = a ? r.display : "", e[jo] && (r.display = "none"));
}
var Lo = /\s*!important$/;
function Ro(e, t, n) {
	if (p(n)) n.forEach((n) => Ro(e, t, n));
	else if (n ??= "", t.startsWith("--")) e.setProperty(t, n);
	else {
		let r = Vo(e, t);
		Lo.test(n) ? e.setProperty(j(r), n.replace(Lo, ""), "important") : e[r] = n;
	}
}
var zo = [
	"Webkit",
	"Moz",
	"ms"
], Bo = {};
function Vo(e, t) {
	let n = Bo[t];
	if (n) return n;
	let r = k(t);
	if (r !== "filter" && r in e) return Bo[t] = r;
	r = M(r);
	for (let n = 0; n < zo.length; n++) {
		let i = zo[n] + r;
		if (i in e) return Bo[t] = i;
	}
	return t;
}
function Ho(e, t, n, r) {
	return e.tagName === "TEXTAREA" && (t === "width" || t === "height") && v(r) && n === r;
}
var Uo = "http://www.w3.org/1999/xlink";
function Wo(e, t, n, r, i, a = me(t)) {
	r && t.startsWith("xlink:") ? n == null ? e.removeAttributeNS(Uo, t.slice(6, t.length)) : e.setAttributeNS(Uo, t, n) : n == null || a && !he(n) ? e.removeAttribute(t) : e.setAttribute(t, a ? "" : y(n) ? String(n) : n);
}
function Go(e, t, n, r, i) {
	if (t === "innerHTML" || t === "textContent") {
		n != null && (e[t] = t === "innerHTML" ? no(n) : n);
		return;
	}
	let a = e.tagName;
	if (t === "value" && a !== "PROGRESS" && !a.includes("-")) {
		let r = a === "OPTION" ? e.getAttribute("value") || "" : e.value, i = n == null ? e.type === "checkbox" ? "on" : "" : String(n);
		(r !== i || !("_value" in e)) && (e.value = i), n ?? e.removeAttribute(t), e._value = n;
		return;
	}
	let o = !1;
	if (n === "" || n == null) {
		let r = typeof e[t];
		r === "boolean" ? n = he(n) : n == null && r === "string" ? (n = "", o = !0) : r === "number" && (n = 0, o = !0);
	}
	try {
		e[t] = n;
	} catch {}
	o && e.removeAttribute(i || t);
}
function Ko(e, t, n, r) {
	e.addEventListener(t, n, r);
}
function qo(e, t, n, r) {
	e.removeEventListener(t, n, r);
}
var Jo = /* @__PURE__ */ Symbol("_vei");
function Yo(e, t, n, r, i = null) {
	let a = e[Jo] || (e[Jo] = {}), o = a[t];
	if (r && o) o.value = r;
	else {
		let [n, s] = Zo(t);
		r ? Ko(e, n, a[t] = ts(r, i), s) : o && (qo(e, n, o, s), a[t] = void 0);
	}
}
var Xo = /(?:Once|Passive|Capture)$/;
function Zo(e) {
	let t;
	if (Xo.test(e)) {
		t = {};
		let n;
		for (; n = e.match(Xo);) e = e.slice(0, e.length - n[0].length), t[n[0].toLowerCase()] = !0;
	}
	return [e[2] === ":" ? e.slice(3) : j(e.slice(2)), t];
}
var Qo = 0, $o = /* @__PURE__ */ Promise.resolve(), es = () => Qo ||= ($o.then(() => Qo = 0), Date.now());
function ts(e, t) {
	let n = (e) => {
		if (!e._vts) e._vts = Date.now();
		else if (e._vts <= n.attached) return;
		let r = n.value;
		if (p(r)) {
			let n = e.stopImmediatePropagation;
			e.stopImmediatePropagation = () => {
				n.call(e), e._stopped = !0;
			};
			let i = r.slice(), a = [e];
			for (let n = 0; n < i.length && !e._stopped; n++) {
				let e = i[n];
				e && cn(e, t, 5, a);
			}
		} else cn(r, t, 5, [e]);
	};
	return n.value = e, n.attached = es(), n;
}
var ns = (e) => e.charCodeAt(0) === 111 && e.charCodeAt(1) === 110 && e.charCodeAt(2) > 96 && e.charCodeAt(2) < 123, rs = (e, t, n, r, i, a) => {
	let o = i === "svg";
	t === "class" ? ko(e, r, o) : t === "style" ? Io(e, n, r) : s(t) ? c(t) || Yo(e, t, n, r, a) : (t[0] === "." ? (t = t.slice(1), !0) : t[0] === "^" ? (t = t.slice(1), !1) : is(e, t, r, o)) ? (Go(e, t, r), !e.tagName.includes("-") && (t === "value" || t === "checked" || t === "selected") && Wo(e, t, r, o, a, t !== "value")) : e._isVueCE && (as(e, t) || e._def.__asyncLoader && (/[A-Z]/.test(t) || !v(r))) ? Go(e, k(t), r, a, t) : (t === "true-value" ? e._trueValue = r : t === "false-value" && (e._falseValue = r), Wo(e, t, r, o));
};
function is(e, t, n, r) {
	if (r) return !!(t === "innerHTML" || t === "textContent" || t in e && ns(t) && _(n));
	if (t === "spellcheck" || t === "draggable" || t === "translate" || t === "autocorrect" || t === "sandbox" && e.tagName === "IFRAME" || t === "form" || t === "list" && e.tagName === "INPUT" || t === "type" && e.tagName === "TEXTAREA") return !1;
	if (t === "width" || t === "height") {
		let t = e.tagName;
		if (t === "IMG" || t === "VIDEO" || t === "CANVAS" || t === "SOURCE") return !1;
	}
	return ns(t) && v(n) ? !1 : t in e;
}
function as(e, t) {
	let n = e._def.props;
	if (!n) return !1;
	let r = k(t);
	return Array.isArray(n) ? n.some((e) => k(e) === r) : Object.keys(n).some((e) => k(e) === r);
}
var os = (e) => {
	let t = e.props["onUpdate:modelValue"] || !1;
	return p(t) ? (e) => ne(t, e) : t;
};
function ss(e) {
	e.target.composing = !0;
}
function cs(e) {
	let t = e.target;
	t.composing && (t.composing = !1, t.dispatchEvent(new Event("input")));
}
var ls = /* @__PURE__ */ Symbol("_assign");
function us(e, t, n) {
	return t && (e = e.trim()), n && (e = ie(e)), e;
}
var Z = {
	created(e, { modifiers: { lazy: t, trim: n, number: r } }, i) {
		e[ls] = os(i);
		let a = r || i.props && i.props.type === "number";
		Ko(e, t ? "change" : "input", (t) => {
			t.target.composing || e[ls](us(e.value, n, a));
		}), (n || a) && Ko(e, "change", () => {
			e.value = us(e.value, n, a);
		}), t || (Ko(e, "compositionstart", ss), Ko(e, "compositionend", cs), Ko(e, "change", cs));
	},
	mounted(e, { value: t }) {
		e.value = t ?? "";
	},
	beforeUpdate(e, { value: t, oldValue: n, modifiers: { lazy: r, trim: i, number: a } }, o) {
		if (e[ls] = os(o), e.composing) return;
		let s = (a || e.type === "number") && !/^0\d/.test(e.value) ? ie(e.value) : e.value, c = t ?? "";
		if (s === c) return;
		let l = e.getRootNode();
		(l instanceof Document || l instanceof ShadowRoot) && l.activeElement === e && e.type !== "range" && (r && t === n || i && e.value.trim() === c) || (e.value = c);
	}
}, ds = {
	deep: !0,
	created(e, t, n) {
		e[ls] = os(n), Ko(e, "change", () => {
			let t = e._modelValue, n = gs(e), r = e.checked, i = e[ls];
			if (p(t)) {
				let e = ve(t, n), a = e !== -1;
				if (r && !a) i(t.concat(n));
				else if (!r && a) {
					let n = [...t];
					n.splice(e, 1), i(n);
				}
			} else if (h(t)) {
				let e = new Set(t);
				r ? e.add(n) : e.delete(n), i(e);
			} else i(_s(e, r));
		});
	},
	mounted: fs,
	beforeUpdate(e, t, n) {
		e[ls] = os(n), fs(e, t, n);
	}
};
function fs(e, { value: t, oldValue: n }, r) {
	e._modelValue = t;
	let i;
	if (p(t)) i = ve(t, r.props.value) > -1;
	else if (h(t)) i = t.has(r.props.value);
	else {
		if (t === n) return;
		i = _e(t, _s(e, !0));
	}
	e.checked !== i && (e.checked = i);
}
var ps = {
	created(e, { value: t }, n) {
		e.checked = _e(t, n.props.value), e[ls] = os(n), Ko(e, "change", () => {
			e[ls](gs(e));
		});
	},
	beforeUpdate(e, { value: t, oldValue: n }, r) {
		e[ls] = os(r), t !== n && (e.checked = _e(t, r.props.value));
	}
}, ms = {
	deep: !0,
	created(e, { value: t, modifiers: { number: n } }, r) {
		let i = h(t);
		Ko(e, "change", () => {
			let t = Array.prototype.filter.call(e.options, (e) => e.selected).map((e) => n ? ie(gs(e)) : gs(e));
			e[ls](e.multiple ? i ? new Set(t) : t : t[0]), e._assigning = !0, vn(() => {
				e._assigning = !1;
			});
		}), e[ls] = os(r);
	},
	mounted(e, { value: t }) {
		hs(e, t);
	},
	beforeUpdate(e, t, n) {
		e[ls] = os(n);
	},
	updated(e, { value: t }) {
		e._assigning || hs(e, t);
	}
};
function hs(e, t) {
	let n = e.multiple, r = p(t);
	if (!(n && !r && !h(t))) {
		for (let i = 0, a = e.options.length; i < a; i++) {
			let a = e.options[i], o = gs(a);
			if (n) if (r) {
				let e = typeof o;
				e === "string" || e === "number" ? a.selected = t.some((e) => String(e) === String(o)) : a.selected = ve(t, o) > -1;
			} else a.selected = t.has(o);
			else if (_e(gs(a), t)) {
				e.selectedIndex !== i && (e.selectedIndex = i);
				return;
			}
		}
		!n && e.selectedIndex !== -1 && (e.selectedIndex = -1);
	}
}
function gs(e) {
	return "_value" in e ? e._value : e.value;
}
function _s(e, t) {
	let n = t ? "_trueValue" : "_falseValue";
	return n in e ? e[n] : t;
}
var vs = {
	created(e, t, n) {
		bs(e, t, n, null, "created");
	},
	mounted(e, t, n) {
		bs(e, t, n, null, "mounted");
	},
	beforeUpdate(e, t, n, r) {
		bs(e, t, n, r, "beforeUpdate");
	},
	updated(e, t, n, r) {
		bs(e, t, n, r, "updated");
	}
};
function ys(e, t) {
	switch (e) {
		case "SELECT": return ms;
		case "TEXTAREA": return Z;
		default: switch (t) {
			case "checkbox": return ds;
			case "radio": return ps;
			default: return Z;
		}
	}
}
function bs(e, t, n, r, i) {
	let a = ys(e.tagName, n.props && n.props.type)[i];
	a && a(e, t, n, r);
}
var xs = [
	"ctrl",
	"shift",
	"alt",
	"meta"
], Ss = {
	stop: (e) => e.stopPropagation(),
	prevent: (e) => e.preventDefault(),
	self: (e) => e.target !== e.currentTarget,
	ctrl: (e) => !e.ctrlKey,
	shift: (e) => !e.shiftKey,
	alt: (e) => !e.altKey,
	meta: (e) => !e.metaKey,
	left: (e) => "button" in e && e.button !== 0,
	middle: (e) => "button" in e && e.button !== 1,
	right: (e) => "button" in e && e.button !== 2,
	exact: (e, t) => xs.some((n) => e[`${n}Key`] && !t.includes(n))
}, Cs = (e, t) => {
	if (!e) return e;
	let n = e._withMods ||= {}, r = t.join(".");
	return n[r] || (n[r] = ((n, ...r) => {
		for (let e = 0; e < t.length; e++) {
			let r = Ss[t[e]];
			if (r && r(n, t)) return;
		}
		return e(n, ...r);
	}));
}, ws = {
	esc: "escape",
	space: " ",
	up: "arrow-up",
	left: "arrow-left",
	right: "arrow-right",
	down: "arrow-down",
	delete: "backspace"
}, Ts = (e, t) => {
	let n = e._withKeys ||= {}, r = t.join(".");
	return n[r] || (n[r] = ((n) => {
		if (!("key" in n)) return;
		let r = j(n.key);
		if (t.some((e) => e === r || ws[e] === r)) return e(n);
	}));
}, Es = /* @__PURE__ */ l({ patchProp: rs }, so), Ds;
function Os() {
	return Ds ||= Zi(Es);
}
var ks = ((...e) => {
	let t = Os().createApp(...e), { mount: n } = t;
	return t.mount = (e) => {
		let r = js(e);
		if (!r) return;
		let i = t._component;
		!_(i) && !i.render && !i.template && (i.template = r.innerHTML), r.nodeType === 1 && (r.textContent = "");
		let a = n(r, !1, As(r));
		return r instanceof Element && (r.removeAttribute("v-cloak"), r.setAttribute("data-v-app", "")), a;
	}, t;
});
function As(e) {
	if (e instanceof SVGElement) return "svg";
	if (typeof MathMLElement == "function" && e instanceof MathMLElement) return "mathml";
}
function js(e) {
	return v(e) ? document.querySelector(e) : e;
}
var Ms = {
	反馈: "反馈",
	反馈问题: "反馈问题",
	复制并打开反馈页: "复制并打开反馈页",
	仅复制: "仅复制",
	"以下是可编辑的报错草稿。GitHub 反馈为公开内容，请检查是否包含隐私信息。不会自动提交。": "以下是可编辑的报错草稿。GitHub 反馈为公开内容，请检查是否包含隐私信息。不会自动提交。",
	反馈草稿: "反馈草稿",
	"已复制反馈草稿。": "已复制反馈草稿。",
	"已复制。请在 GitHub 粘贴并提交反馈。": "已复制。请在 GitHub 粘贴并提交反馈。",
	"已复制，但未能打开反馈页。请手动打开链接。": "已复制，但未能打开反馈页。请手动打开链接。",
	"复制失败，请手动选中草稿复制。": "复制失败，请手动选中草稿复制。",
	诊断详情: "诊断详情",
	查看诊断详情: "查看诊断详情",
	完整诊断信息: "完整诊断信息",
	"填写后优先使用此代理。留空时自动使用 Easy Net 已连接的代理，再尝试 Windows 手动系统代理；均未设置时直连。直连地址保持直连，网页界面仍遵循系统设置。": "填写后优先使用此代理。留空时自动使用 Easy Net 已连接的代理，再尝试 Windows 手动系统代理；均未设置时直连。直连地址保持直连，网页界面仍遵循系统设置。",
	网络代理管理: "网络代理管理",
	"Easy Net 导航": "Easy Net 导航",
	连接由你掌控: "连接由你掌控",
	代理连接: "代理连接",
	"仅控制 Easy Net 本地代理，不会自动修改 Windows 系统代理。": "仅控制 Easy Net 本地代理，不会自动修改 Windows 系统代理。",
	"切换中…": "切换中…",
	代理未就绪: "代理未就绪",
	代理连接路径: "代理连接路径",
	暂无地址: "暂无地址",
	代理下载速度波形: "代理下载速度波形",
	"正在收集代理流量…": "正在收集代理流量…",
	"代理未连接，未采样": "代理未连接，未采样",
	实时代理流量: "实时代理流量",
	公网出口位置: "公网出口位置",
	节点名称不是公网出口位置: "节点名称不是公网出口位置",
	"下载（实时）": "下载（实时）",
	"上传（实时）": "上传（实时）",
	节点选择: "节点选择",
	按节点名称中的地区筛选: "按节点名称中的地区筛选",
	亚洲: "亚洲",
	美洲: "美洲",
	信号: "信号",
	路由模式: "路由模式",
	"按规则分流访问流量（推荐）": "按规则分流访问流量（推荐）",
	"送入 Easy Net 的连接统一使用全局线路。": "送入 Easy Net 的连接统一使用全局线路。",
	"送入 Easy Net 的连接直接访问，不经订阅节点。": "送入 Easy Net 的连接直接访问，不经订阅节点。",
	"开启代理后可切换路由模式。": "开启代理后可切换路由模式。",
	订阅管理: "订阅管理",
	我的订阅: "我的订阅",
	"更新于 {time}": "更新于 {time}",
	本地导入的配置: "本地导入的配置",
	还没有订阅: "还没有订阅",
	"正在读取节点…": "正在读取节点…",
	"出口 IP 未检测": "出口 IP 未检测",
	不经过订阅节点: "不经过订阅节点",
	此选中线路会阻止连接: "此选中线路会阻止连接",
	等待代理返回线路信息: "等待代理返回线路信息",
	开启代理后加载线路: "开启代理后加载线路",
	"按延迟估算，第 {level} 档": "按延迟估算，第 {level} 档",
	"测试 {node} 的延迟": "测试 {node} 的延迟",
	当前分组没有可选线路: "当前分组没有可选线路",
	没有匹配的线路: "没有匹配的线路",
	选择最快: "选择最快",
	未测速: "未测速",
	"测速中…": "测速中…",
	未检测: "未检测",
	"正在读取网络状态…": "正在读取网络状态…",
	已保存模型选择: "已保存模型选择",
	全局约束已保存: "全局约束已保存",
	需要准备: "需要准备",
	此设备不支持: "此设备不支持",
	状态不可用: "状态不可用",
	"没有可用的实时模型。请先在模型与供应商设置中配置。": "没有可用的实时模型。请先在模型与供应商设置中配置。",
	"已保存的模型不可用。请选择一个可用模型。": "已保存的模型不可用。请选择一个可用模型。",
	打开语音设置: "打开语音设置",
	朗读桌面字幕: "朗读桌面字幕",
	"请不要使用控制字符，且不超过 2000 字。": "请不要使用控制字符，且不超过 2000 字。",
	约束有未保存的修改: "约束有未保存的修改",
	保存约束: "保存约束",
	"未启用模型（{0}）": "未启用模型（{0}）",
	语音识别模块: "语音识别模块",
	语音播报模块: "语音播报模块",
	音色工坊依赖: "音色工坊依赖",
	"Sunday 更新": "Sunday 更新",
	"Sunday 下载": "Sunday 下载",
	正在读取状态: "正在读取状态",
	待下载: "待下载",
	正在解包: "正在解包",
	下载未完成: "下载未完成",
	工坊正在训练: "工坊正在训练",
	此设备暂不支持: "此设备暂不支持",
	未开始: "未开始",
	正在移交安装: "正在移交安装",
	"连接暂不可用，正在重新读取": "连接暂不可用，正在重新读取",
	"已下载并校验，待安装": "已下载并校验，待安装",
	"已知缺件 {size}，另有组件大小待确认": "已知缺件 {size}，另有组件大小待确认",
	部分组件大小待确认: "部分组件大小待确认",
	"还需下载 {size}": "还需下载 {size}",
	"当前文件 {received} / {total}": "当前文件 {received} / {total}",
	"已接收 {received}，总量待确认": "已接收 {received}，总量待确认",
	正在停止: "正在停止",
	"下载未完成，请重试。": "下载未完成，请重试。",
	"网络中断，可重试。": "网络中断，可重试。",
	"无法写入，请检查空间或权限。": "无法写入，请检查空间或权限。",
	"文件未通过校验，请重试。": "文件未通过校验，请重试。",
	"已有任务正在进行，请稍后重试。": "已有任务正在进行，请稍后重试。",
	正在校验安装包: "正在校验安装包",
	"离开这里，下载也会继续。可在「下载」或语音设置查看进度。": "离开这里，下载也会继续。可在「下载」或语音设置查看进度。",
	下载阶段未完成: "下载阶段未完成",
	文件校验未完成: "文件校验未完成",
	解包未完成: "解包未完成",
	代理: "代理",
	加速: "加速",
	互联: "互联",
	网络检查: "网络检查",
	"网络与 DNS": "网络与 DNS",
	连接: "连接",
	防护: "防护",
	高级与记录: "高级与记录",
	"听得到，也看得到共享画面。": "听得到，也看得到共享画面。",
	"麦克风就绪，正在等待共享画面。": "麦克风就绪，正在等待共享画面。",
	"已收到共享画面，正在准备麦克风。": "已收到共享画面，正在准备麦克风。",
	"正在准备麦克风和共享画面。": "正在准备麦克风和共享画面。",
	"未收到共享屏幕的第一帧，实时模式已停止。": "未收到共享屏幕的第一帧，实时模式已停止。",
	实时模式模型: "实时模式模型",
	"请在更多中选择可用的实时模型。": "请在更多中选择可用的实时模型。",
	"所选模型下次进入生效。": "所选模型下次进入生效。",
	"实时模式使用所选模型 {0}，会开启整屏共享和麦克风。": "实时模式使用所选模型 {0}，会开启整屏共享和麦克风。",
	"正在共享整屏。结束实时模式可停止共享。": "正在共享整屏。结束实时模式可停止共享。",
	"屏幕画面和识别文字会发送至 OpenCode Go；麦克风音频留在本机。": "屏幕画面和识别文字会发送至 OpenCode Go；麦克风音频留在本机。",
	"无法读取实时模式模型。": "无法读取实时模式模型。",
	"无法保存实时模式模型。": "无法保存实时模式模型。",
	实时模型选项: "实时模型选项",
	"使用本地 Tide": "使用本地 Tide",
	"使用 OpenCode Go 会发送所选共享画面和语音转写；麦克风音频留在本机。": "使用 OpenCode Go 会发送所选共享画面和语音转写；麦克风音频留在本机。",
	"使用 OpenCode Go": "使用 OpenCode Go",
	"进入后共享整个屏幕并启用麦克风。使用本地 Tide 时，实时输入输出只在本机处理。": "进入后共享整个屏幕并启用麦克风。使用本地 Tide 时，实时输入输出只在本机处理。",
	语音: "语音",
	正在朗读: "正在朗读",
	"显存不足，请释放显存后重试": "显存不足，请释放显存后重试",
	关闭本地听写: "关闭本地听写",
	朗读回复: "朗读回复",
	"本机合成，正文不上传": "本机合成，正文不上传",
	下载并朗读: "下载并朗读",
	正在校验语音包: "正在校验语音包",
	正在下载语音包: "正在下载语音包",
	语音包进度: "语音包进度",
	检查语音包: "检查语音包",
	上一句: "上一句",
	下一句: "下一句",
	朗读音色: "朗读音色",
	朗读语气: "朗读语气",
	朗读速度: "朗读速度",
	等待下一句: "等待下一句",
	正在合成语音: "正在合成语音",
	继续朗读: "继续朗读",
	暂停朗读: "暂停朗读",
	停止朗读: "停止朗读",
	此版本暂不支持本机朗读: "此版本暂不支持本机朗读",
	这条回复没有可朗读的正文: "这条回复没有可朗读的正文",
	"回复过长，暂时无法朗读": "回复过长，暂时无法朗读",
	"语音包下载中断，请检查网络": "语音包下载中断，请检查网络",
	语音包安装空间不足: "语音包安装空间不足",
	"语音包校验失败，请重新下载": "语音包校验失败，请重新下载",
	未能安装语音包: "未能安装语音包",
	"朗读中断，请重试": "朗读中断，请重试",
	月白: "月白",
	春禾: "春禾",
	青屿: "青屿",
	澄川: "澄川",
	随文变调: "随文变调",
	自然: "自然",
	轻柔: "轻柔",
	明快: "明快",
	沉稳: "沉稳",
	好奇: "好奇",
	sunday: "sunday",
	"sunday · 情感合成": "sunday · 情感合成",
	"轻量合成 · CPU": "轻量合成 · CPU",
	舒缓: "舒缓",
	常速: "常速",
	轻快: "轻快",
	"显存不足，请释放显存或改用轻量音色": "显存不足，请释放显存或改用轻量音色",
	后台模型: "后台模型",
	跟随聊天模型: "跟随聊天模型",
	"后台模型不可用时，使用当前或最近的聊天模型。": "后台模型不可用时，使用当前或最近的聊天模型。",
	继续配置: "继续配置",
	自定义服务: "自定义服务",
	选择预设: "选择预设",
	"自动整理记忆，并在会话中使用。": "自动整理记忆，并在会话中使用。",
	代理偏好: "代理偏好",
	偏好: "偏好",
	"这些偏好适用于整个工作台，可随时在设置中调整。": "这些偏好适用于整个工作台，可随时在设置中调整。",
	默认审批: "默认审批",
	主动记忆: "主动记忆",
	"例如：用中文回复，并在修改文件前说明计划。": "例如：用中文回复，并在修改文件前说明计划。",
	直接开始: "直接开始",
	"稍后配置，直接开始": "稍后配置，直接开始",
	配置进度: "配置进度",
	连接第一个模型: "连接第一个模型",
	"正在检查并保存…": "正在检查并保存…",
	验证并继续: "验证并继续",
	"这里只检查模型列表，不发送聊天请求。服务没有模型列表时，可先保存，实际可用性以聊天为准。": "这里只检查模型列表，不发送聊天请求。服务没有模型列表时，可先保存，实际可用性以聊天为准。",
	会话模式: "会话模式",
	轻度: "轻度",
	中等: "中等",
	高强度: "高强度",
	完成配置: "完成配置",
	"无法打开会话：{0}": "无法打开会话：{0}",
	新人引导: "新人引导",
	打开工作目录: "打开工作目录",
	发送第一条消息: "发送第一条消息",
	连接聊天模型: "连接聊天模型",
	选一个工作目录: "选一个工作目录",
	"选择已有项目打开会话，也可以用其他文件夹新建项目。": "选择已有项目打开会话，也可以用其他文件夹新建项目。",
	"选一个文件夹作为项目。Sunday 会一起创建并打开第一个会话。": "选一个文件夹作为项目。Sunday 会一起创建并打开第一个会话。",
	"输入你想做的事，或把下面的示例填入输入框。": "输入你想做的事，或把下面的示例填入输入框。",
	去输入: "去输入",
	新人引导已完成: "新人引导已完成",
	"你可以在当前会话里继续工作。": "你可以在当前会话里继续工作。",
	请选择模型服务: "请选择模型服务",
	配置聊天模型: "配置聊天模型",
	"选择你已有账号的服务，或添加兼容 OpenAI 接口的服务。": "选择你已有账号的服务，或添加兼容 OpenAI 接口的服务。",
	模型服务: "模型服务",
	服务名称: "服务名称",
	"填写服务商提供的模型 ID": "填写服务商提供的模型 ID",
	"获取 API Key": "获取 API Key",
	服务文档: "服务文档",
	稍后配置: "稍后配置",
	"自定义（兼容 OpenAI）": "自定义（兼容 OpenAI）",
	"选择模型服务并填写 API Key": "选择模型服务并填写 API Key",
	"开始使用 Sunday": "开始使用 Sunday",
	"无法退出 Sunday。请完全退出应用，让安装程序继续。": "无法退出 Sunday。请完全退出应用，让安装程序继续。",
	交互内容: "交互内容",
	"关掉卡片不会中断下载，可以继续用 Sunday；点左上角的更新图标回来看进度。": "关掉卡片不会中断下载，可以继续用 Sunday；点左上角的更新图标回来看进度。",
	"安装包已下载并校验；点「立即安装」后 Sunday 会退出，装好后自动打开。": "安装包已下载并校验；点「立即安装」后 Sunday 会退出，装好后自动打开。",
	更新已就绪: "更新已就绪",
	查看代码: "查看代码",
	"交互内容运行失败，可查看代码或重试": "交互内容运行失败，可查看代码或重试",
	"交互内容过大，请缩小后重试": "交互内容过大，请缩小后重试",
	"交互内容未能加载，可查看代码或重试": "交互内容未能加载，可查看代码或重试",
	成稿: "成稿",
	编辑成稿: "编辑成稿",
	说明: "说明",
	信息: "信息",
	提示: "提示",
	注意: "注意",
	警告: "警告",
	" · 依赖保留": " · 依赖保留",
	" · 待审核 {0}": " · 待审核 {0}",
	" 个": " 个",
	" 个记录": " 个记录",
	" 分组": " 分组",
	" 子代理时间线": " 子代理时间线",
	" 时间线": " 时间线",
	" 条": " 条",
	" 的记录": " 的记录",
	" 输入框": " 输入框",
	"# Sub-agent 委派指南\n在此编写自然语言指令，将注入到主 Agent 系统提示词中…": "# Sub-agent 委派指南\n在此编写自然语言指令，将注入到主 Agent 系统提示词中…",
	"# 全局约束\n对所有项目生效的指令。项目级 AGENTS.md 会在此基础上叠加…": "# 全局约束\n对所有项目生效的指令。项目级 AGENTS.md 会在此基础上叠加…",
	"# 输入：{0}": "# 输入：{0}",
	"# 输出：{0}": "# 输出：{0}",
	"# 项目级约束\n项目专属指令，会叠加在全局约束之上…": "# 项目级约束\n项目专属指令，会叠加在全局约束之上…",
	"(项目根)": "(项目根)",
	"* 或工具名，多个用 | 分隔": "* 或工具名，多个用 | 分隔",
	"+ 添加节点": "+ 添加节点",
	"+ 添加输入": "+ 添加输入",
	"+ 添加输出": "+ 添加输出",
	"+ 输入端口": "+ 输入端口",
	"+ 输出端口": "+ 输出端口",
	"AGENTS.md · 移动端全局规则": "AGENTS.md · 移动端全局规则",
	"AGENTS.md 内容": "AGENTS.md 内容",
	"AGENTS.md 已保存": "AGENTS.md 已保存",
	"AI 创意": "AI 创意",
	"AI 模式": "AI 模式",
	"AI（兼容）": "AI（兼容）",
	"API 地址": "API 地址",
	"API 基础 URL": "API 基础 URL",
	"API 基础 URL 必须与所选供应商一致": "API 基础 URL 必须与所选供应商一致",
	"API 配置": "API 配置",
	"Agent 保护区域": "Agent 保护区域",
	"Agent 工具": "Agent 工具",
	"Agent 生成": "Agent 生成",
	"Agent 锁定了这段内容": "Agent 锁定了这段内容",
	"Core App Server 连接失败": "Core App Server 连接失败",
	"DuckDuckGo 本地代理端口": "DuckDuckGo 本地代理端口",
	"DuckDuckGo 本地代理端口（可选）": "DuckDuckGo 本地代理端口（可选）",
	"Enter 续列表 · Tab 缩进": "Enter 续列表 · Tab 缩进",
	"GPL/AGPL 组件以独立进程运行、仓库不携带代码；LamTools 仅按固定 JSON 契约调用（详见 docs/web-search-module.md）。": "GPL/AGPL 组件以独立进程运行、仓库不携带代码；LamTools 仅按固定 JSON 契约调用（详见 docs/web-search-module.md）。",
	"HTTP 代理": "HTTP 代理",
	"ISO 时间": "ISO 时间",
	"JSON 文件与模板": "JSON 文件与模板",
	"Linux 直接运行本机命令，不提供 Windows shell 选择。": "Linux 直接运行本机命令，不提供 Windows shell 选择。",
	"MCP 工具名": "MCP 工具名",
	"MCP 工具名不能为空": "MCP 工具名不能为空",
	"Markdown 笔记工作区": "Markdown 笔记工作区",
	"Python 脚本": "Python 脚本",
	"Python 脚本（兼容）": "Python 脚本（兼容）",
	"Python 表达式": "Python 表达式",
	"RAG 不可用": "RAG 不可用",
	"SKILL.md 正文，加载后应遵循的指引": "SKILL.md 正文，加载后应遵循的指引",
	"Study 未启用": "Study 未启用",
	"Sub Agent 思考模式": "Sub Agent 思考模式",
	"Sub Agent 模型": "Sub Agent 模型",
	"Sunday 工作区": "Sunday 工作区",
	"Sunday 设置": "Sunday 设置",
	"URL 不能为空": "URL 不能为空",
	"Web Search 引擎": "Web Search 引擎",
	"[…截断，仅显示尾部…]\n": "[…截断，仅显示尾部…]\n",
	"^子代理\\s+(.+?)\\s+({0})\\s*[：:]\\s*([\\s\\S]+)$": "^子代理\\s+(.+?)\\s+({0})\\s*[：:]\\s*([\\s\\S]+)$",
	"^子代理\\s+(.+?)\\s+({0})\\s*。?\\s*$": "^子代理\\s+(.+?)\\s+({0})\\s*。?\\s*$",
	"at（ISO 时间）": "at（ISO 时间）",
	"baidu（百度，国内可达）": "baidu（百度，国内可达）",
	"bing（必应中文）": "bing（必应中文）",
	"command (Shell 命令)": "command (Shell 命令)",
	"command 不能为空": "command 不能为空",
	"ddg（DuckDuckGo，海外）": "ddg（DuckDuckGo，海外）",
	"hook 失败时阻断执行": "hook 失败时阻断执行",
	"hooks.json 内容": "hooks.json 内容",
	"hooks.json 当前无法解析（不是合法 JSON），已取消保存。请先到「原始配置」视图修复后再添加 Hook。": "hooks.json 当前无法解析（不是合法 JSON），已取消保存。请先到「原始配置」视图修复后再添加 Hook。",
	"http (HTTP 请求)": "http (HTTP 请求)",
	"load_context.jsonc · 移动端全局加载规则": "load_context.jsonc · 移动端全局加载规则",
	"mcp (MCP 工具)": "mcp (MCP 工具)",
	"prompt (内联提示)": "prompt (内联提示)",
	"websearch.jsonc 内容": "websearch.jsonc 内容",
	"y = x * 2（输入端口名当变量，给输出端口名赋值）": "y = x * 2（输入端口名当变量，给输出端口名赋值）",
	"{0} {1}": "{0} {1}",
	"{0} {1} {2}": "{0} {1} {2}",
	"{0} {1} 失败{2}": "{0} {1} 失败{2}",
	"{0} {1} 详情": "{0} {1} 详情",
	"{0} {1}{2}": "{0} {1}{2}",
	"{0} · 文件保留": "{0} · 文件保留",
	"{0} · 项目设置": "{0} · 项目设置",
	"{0} › {1}编辑 {2}": "{0} › {1}编辑 {2}",
	"{0} › 编辑 {1}": "{0} › 编辑 {1}",
	"{0} 个工具": "{0} 个工具",
	"{0} 个文件": "{0} 个文件",
	"{0} 个文件 · {1}": "{0} 个文件 · {1}",
	"{0} 个进程 · {1} 个运行中": "{0} 个进程 · {1} 个运行中",
	"{0} 会话操作": "{0} 会话操作",
	"{0} 分段": "{0} 分段",
	"{0} 分钟前": "{0} 分钟前",
	"{0} 天前": "{0} 天前",
	"{0} 学习进度 {1}%": "{0} 学习进度 {1}%",
	"{0} 小时前": "{0} 小时前",
	"{0} 开关": "{0} 开关",
	"{0} 成果操作": "{0} 成果操作",
	"{0} 文本预览": "{0} 文本预览",
	"{0} 文档": "{0} 文档",
	"{0} 次调用": "{0} 次调用",
	"{0} 段": "{0} 段",
	"{0} 的操作": "{0} 的操作",
	"{0} 的格式工具": "{0} 的格式工具",
	"{0} 的过程": "{0} 的过程",
	"{0} 秒": "{0} 秒",
	"{0} 至 {1}": "{0} 至 {1}",
	"{0} 行": "{0} 行",
	"{0} 详情": "{0} 详情",
	"{0} 附件操作": "{0} 附件操作",
	"{0} 项 · 文件保留": "{0} 项 · 文件保留",
	"{0} 项目操作": "{0} 项目操作",
	"{0}/.lam/config/subagent/settings.json": "{0}/.lam/config/subagent/settings.json",
	"{0}/{1} 在线": "{0}/{1} 在线",
	"{0}s 后重试：{1}": "{0}s 后重试：{1}",
	"{0}{1}": "{0}{1}",
	"{0}关闭 {1}": "{0}关闭 {1}",
	"{0}内容": "{0}内容",
	"{0}分": "{0}分",
	"{0}原上下文已保留": "{0}原上下文已保留",
	"{0}向 {1} 发送消息": "{0}向 {1} 发送消息",
	"{0}天": "{0}天",
	"{0}小时": "{0}小时",
	"{0}必须是正数": "{0}必须是正数",
	"{0}接收 {1} 的消息": "{0}接收 {1} 的消息",
	"{0}操作": "{0}操作",
	"{0}月{1}日": "{0}月{1}日",
	"{0}标题": "{0}标题",
	"{0}说明": "{0}说明",
	"{0}运行详情": "{0}运行详情",
	"{0}颜色节点": "{0}颜色节点",
	"{0}（{1}–{2}）": "{0}（{1}–{2}）",
	"{0}（当前配置）": "{0}（当前配置）",
	"{0}，不可点击": "{0}，不可点击",
	"{0}，打开子代理面板": "{0}，打开子代理面板",
	"· 优先级": "· 优先级",
	"· 历史": "· 历史",
	"· 对话": "· 对话",
	"· 将自动添加模板内模型": "· 将自动添加模板内模型",
	"· 已登录": "· 已登录",
	"· 来源：": "· 来源：",
	"· 运行": "· 运行",
	通过: "通过",
	"。注入顺序：先全局约束（.lam/core/config/AGENTS.md），再本文件，两者相加。全局约束在「设置 → 上下文」内编辑。": "。注入顺序：先全局约束（.lam/core/config/AGENTS.md），再本文件，两者相加。全局约束在「设置 → 上下文」内编辑。",
	"「{0}」文件夹里的方案 — 点开读全文，就绪后开工。": "「{0}」文件夹里的方案 — 点开读全文，就绪后开工。",
	"」将被删除": "」将被删除",
	"」将被删除，且无法恢复。": "」将被删除，且无法恢复。",
	"」文件夹里的方案 — 点开读全文，就绪后开工。": "」文件夹里的方案 — 点开读全文，就绪后开工。",
	"」文件夹；写好后就出现在这里。 方案是一篇普通的 Markdown 文档，你也可以直接新建一篇来写。": "」文件夹；写好后就出现在这里。 方案是一篇普通的 Markdown 文档，你也可以直接新建一篇来写。",
	"」还有没保存的内容，离开就会丢掉。": "」还有没保存的内容，离开就会丢掉。",
	"一个 Step 是一次模型响应及其后续工具结果；默认保留 0 个 Step，历史会全部汇总；随后程序会将最新 20 条用户指令原文追加为编号的“Recent user messages”段落。令牌预算不足时较早条目会静默丢弃。": "一个 Step 是一次模型响应及其后续工具结果；默认保留 0 个 Step，历史会全部汇总；随后程序会将最新 20 条用户指令原文追加为编号的“Recent user messages”段落。令牌预算不足时较早条目会静默丢弃。",
	"一个本地优先的 Agent 工作台：管理会话、记忆与自动化任务， 你的数据与配置都留在本机。": "一个本地优先的 Agent 工作台：管理会话、记忆与自动化任务， 你的数据与配置都留在本机。",
	一句话说明这个技能的用途: "一句话说明这个技能的用途",
	一次性: "一次性",
	"一次性触发器需要 at 时间": "一次性触发器需要 at 时间",
	上一步: "上一步",
	上一页附件: "上一页附件",
	上下文: "上下文",
	"上下文 {0}（{1}）": "上下文 {0}（{1}）",
	"上下文、输出、Temperature 与高级适配": "上下文、输出、Temperature 与高级适配",
	上下文占用: "上下文占用",
	上下文压缩: "上下文压缩",
	上下文已压缩: "上下文已压缩",
	上下文窗口: "上下文窗口",
	上下文菜单: "上下文菜单",
	"上传中…": "上传中…",
	上传失败: "上传失败",
	"上传失败 {0} 个 — {1}": "上传失败 {0} 个 — {1}",
	上传文件: "上传文件",
	"上传文件，或让助手把要留存的产出归入资料库。": "上传文件，或让助手把要留存的产出归入库。",
	上移: "上移",
	"上移 {0}": "上移 {0}",
	上级目录: "上级目录",
	上页: "上页",
	下一个模式: "下一个模式",
	下一页附件: "下一页附件",
	下次: "下次",
	下移: "下移",
	"下移 {0}": "下移 {0}",
	"下载 {0}%": "下载 {0}%",
	下载中: "下载中",
	"下载中…": "下载中…",
	下载安装包: "下载安装包",
	"下载完成 100%": "下载完成 100%",
	"下载完成后点击「立即安装」。": "下载完成后点击「立即安装」。",
	"下载完成后请先退出 Sunday，再运行安装包完成升级。": "下载完成后请先退出 Sunday，再运行安装包完成升级。",
	下页: "下页",
	不使用代理的地址: "不使用代理的地址",
	不可用: "不可用",
	不归档: "不归档",
	不迭代: "不迭代",
	全部星级: "全部星级",
	按最低星级筛选: "按最低星级筛选",
	不限: "不限",
	"与运行时的确认通道已断开，恢复连接后才能提交选择。": "与运行时的确认通道已断开，恢复连接后才能提交选择。",
	个: "个",
	"个 · 工作流 revision": "个 · 工作流 revision",
	个产物: "个产物",
	个人: "个人",
	个文件: "个文件",
	个条目: "个条目",
	个模型: "个模型",
	"个模型，可来自多个供应商": "个模型，可来自多个供应商",
	个节点: "个节点",
	中: "中",
	"中止（默认）": "中止（默认）",
	中继: "中继",
	"中继.{0}": "中继.{0}",
	中继点: "中继点",
	中间产物: "中间产物",
	"中（默认）": "中（默认）",
	"为 {0} 添加第一个模型": "为 {0} 添加第一个模型",
	"为不同工作模式配置模型可用的工具。": "为不同工作模式配置模型可用的工具。",
	"为供应商添加一个可调用的模型。": "为供应商添加一个可调用的模型。",
	主导航: "主导航",
	主界面: "主界面",
	主题: "主题",
	"主题会即时同步到当前 Sunday 界面。": "主题会即时同步到当前 Sunday 界面。",
	"主题和密度只影响当前 Sunday 界面。": "主题和密度只影响当前 Sunday 界面。",
	主题预设: "主题预设",
	"之后可在 Sunday 设置中继续添加供应商、模型或调整权限模式。": "之后可在 Sunday 设置中继续添加供应商、模型或调整权限模式。",
	事件: "事件",
	"事件 · {0}": "事件 · {0}",
	"事件审计（": "事件审计（",
	事件类型: "事件类型",
	"事件类型，如 artifact.changed": "事件类型，如 artifact.changed",
	"事件触发器需要 event_type": "事件触发器需要 event_type",
	于: "于",
	产品发布: "产品发布",
	产物: "产物",
	人工任务: "人工任务",
	人工任务已提交: "人工任务已提交",
	人工协作: "人工协作",
	人工审批: "人工审批",
	"仅在需要时暴露给 Agent": "仅在需要时暴露给 Agent",
	"仅展示用户、中间产物与产物三类。移除只改变成果库状态，不删除文件。": "仅展示用户、中间产物与产物三类。移除只改变成果库状态，不删除文件。",
	"仅支持 .zip 安装包：{0}": "仅支持 .zip 安装包：{0}",
	仅用于建立设备信任: "仅用于建立设备信任",
	从一个新会话开始: "从一个新会话开始",
	"从左侧文件树打开一篇笔记。": "从左侧文件树打开一篇笔记。",
	"从左侧添加一个模型供应商，开始使用 Sunday。": "从左侧添加一个模型供应商，开始使用 Sunday。",
	从当前环境导入: "从当前环境导入",
	从成果库移除: "从成果库移除",
	"从成果库移除 (": "从成果库移除 (",
	"从成果库移除 {0}": "从成果库移除 {0}",
	"从成果库移除？": "从成果库移除？",
	从收藏移除: "从收藏移除",
	从此处另开会话: "从此处另开会话",
	从此节点运行: "从此节点运行",
	"从此节点运行…": "从此节点运行…",
	"从第 {0} 行": "从第 {0} 行",
	从设备文件中选择: "从设备文件中选择",
	从资料库移除: "从库移除",
	代码: "代码",
	代码开发: "代码开发",
	任务: "任务",
	"任务 {0}…": "任务 {0}…",
	"任务创建后，这里会显示每次运行的时间与结果。": "任务创建后，这里会显示每次运行的时间与结果。",
	任务已处理: "任务已处理",
	任务数量: "任务数量",
	任务标题: "任务标题",
	任务类型: "任务类型",
	"任务类型 {0}": "任务类型 {0}",
	"任务类型“{0}”重复，请保留一条。": "任务类型“{0}”重复，请保留一条。",
	"任务运行中，请先停止任务再分叉": "任务运行中，请先停止任务再分叉",
	"任务运行中，请先停止任务再回退": "任务运行中，请先停止任务再回退",
	"任务运行中，请先停止任务再编辑": "任务运行中，请先停止任务再编辑",
	任务页签: "任务页签",
	份方案: "份方案",
	优先级: "优先级",
	"优先级 {0}": "优先级 {0}",
	会参与激活: "会参与激活",
	会话: "会话",
	会话与项目: "会话与项目",
	会话已重命名: "会话已重命名",
	会话操作: "会话操作",
	会话标题: "会话标题",
	估算: "估算",
	位置: "位置",
	低: "低",
	余烬渐变: "余烬渐变",
	作为引导发送: "作为引导发送",
	"使用官方模板自动填充连接信息和模型。": "使用官方模板自动填充连接信息和模型。",
	"使用选定模型生成结果。": "使用选定模型生成结果。",
	"使用默认应用打开？": "使用默认应用打开？",
	"例如 C:\\certs\\root-ca.pem": "例如 C:\\certs\\root-ca.pem",
	"例如 deepseek-v4-flash": "例如 deepseek-v4-flash",
	"例如 http://127.0.0.1:7890": "例如 http://127.0.0.1:7890",
	"例如 localhost,127.0.0.1,::1,.example.com,*.corp.com": "例如 localhost,127.0.0.1,::1,.example.com,*.corp.com",
	"例如：Free": "例如：Free",
	"例如：Review 最近 24 小时的提交，总结可能引入的 bug 和修复建议": "例如：Review 最近 24 小时的提交，总结可能引入的 bug 和修复建议",
	"例如：invoice.created": "例如：invoice.created",
	"例如：quality >= 0.8": "例如：quality >= 0.8",
	"例如：代码审查": "例如：代码审查",
	"例如：偏好": "例如：偏好",
	"例如：导出显示进度": "例如：导出显示进度",
	"例如：我的供应商": "例如：我的供应商",
	"例如：手机项目": "例如：手机项目",
	"例如：每日同步": "例如：每日同步",
	"例如：用户偏好.md": "例如：用户偏好.md",
	"例如：迭代计划": "例如：迭代计划",
	供应商: "供应商",
	供应商列表: "供应商列表",
	供应商名称: "供应商名称",
	供应商已删除: "供应商已删除",
	供应商已更新: "供应商已更新",
	供应商已添加: "供应商已添加",
	供应商空状态: "供应商空状态",
	供应商详情: "供应商详情",
	供应商配置: "供应商配置",
	依赖: "依赖",
	依赖就绪: "依赖就绪",
	依赖未知: "依赖未知",
	依赖缺失: "依赖缺失",
	侧栏滚动条: "侧栏滚动条",
	拖动调整左侧栏宽度: "拖动调整左侧栏宽度",
	便签: "便签",
	"便签.{0}": "便签.{0}",
	保存: "保存",
	保存中: "保存中",
	"保存中…": "保存中…",
	"保存为所有项目的全局基线；项目可单独覆盖。": "保存为所有项目的全局基线；项目可单独覆盖。",
	保存供应商: "保存供应商",
	"保存冲突，请选择处理方式": "保存冲突，请选择处理方式",
	"保存冲突：远端版本已更新。请选择采用远端，或保留本地后重试。": "保存冲突：远端版本已更新。请选择采用远端，或保留本地后重试。",
	保存到: "保存到",
	"保存到全局配置 ~/.lam/core/config/subagent/guide.md。项目级配置请在项目设置内编辑。留空保存则恢复为内置默认。CLI：core subagent guide show/set/edit --scope global": "保存到全局配置 ~/.lam/core/config/subagent/guide.md。项目级配置请在项目设置内编辑。留空保存则恢复为内置默认。CLI：core subagent guide show/set/edit --scope global",
	"保存到项目配置 {0}/.lam/config/subagent/guide.md。留空保存则移除项目级配置，回退到继承的全局 / 内置默认。CLI：core subagent guide show/set/edit --scope project --work-root <root>": "保存到项目配置 {0}/.lam/config/subagent/guide.md。留空保存则移除项目级配置，回退到继承的全局 / 内置默认。CLI：core subagent guide show/set/edit --scope project --work-root <root>",
	"保存到项目配置 {0}/.lam/config/subagent/settings.json。": "保存到项目配置 {0}/.lam/config/subagent/settings.json。",
	"保存后将移除当前项目覆盖，恢复继承全局策略。": "保存后将移除当前项目覆盖，恢复继承全局策略。",
	"保存后新发起的模型、MCP 与命令调用立即按新设置走；已连接的 MCP 服务与已运行的后台命令需重启应用。": "保存后新发起的模型、MCP 与命令调用立即按新设置走；已连接的 MCP 服务与已运行的后台命令需重启应用。",
	"保存在此设备的应用私有 SQLite 配置中。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。": "保存在此设备的应用私有 SQLite 配置中。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。",
	"保存在此设备的应用私有 SQLite 配置中，全局规则叠加到本机工作区。": "保存在此设备的应用私有 SQLite 配置中，全局规则叠加到本机工作区。",
	"保存失败，修改仍保留在当前编辑器。": "保存失败，修改仍保留在当前编辑器。",
	"保存失败：{0}": "保存失败：{0}",
	"保存失败：{0}。你的草稿仍保留，请核对重合区域。": "保存失败：{0}。你的草稿仍保留，请核对重合区域。",
	"保存失败：笔记已被更新，你的草稿仍保留。": "保存失败：笔记已被更新，你的草稿仍保留。",
	保存工作流: "保存工作流",
	"保存工作流（有未保存修改）": "保存工作流（有未保存修改）",
	保存并切换: "保存并切换",
	保存并继续: "保存并继续",
	保存成员: "保存成员",
	保存模型: "保存模型",
	保存触发器: "保存触发器",
	保存配置: "保存配置",
	保持电脑运行: "保持电脑运行",
	工作时防止自动熄屏: "工作时防止自动熄屏",
	"任务执行或实时会话期间保持屏幕开启。工作结束后恢复系统设置，手动锁屏和熄屏不受影响。": "任务执行或实时会话期间保持屏幕开启。工作结束后恢复系统设置，手动锁屏和熄屏不受影响。",
	"保留最近的 Step": "保留最近的 Step",
	保留本地修改并用远端版本号重试保存: "保留本地修改并用远端版本号重试保存",
	保留本地并重试: "保留本地并重试",
	信任: "信任",
	修改于: "修改于",
	"修改后需重启后端生效。": "修改后需重启后端生效。",
	"修改范围：原 {0} 行起，新 {1} 行起": "修改范围：原 {0} 行起，新 {1} 行起",
	候选结论: "候选结论",
	值: "值",
	"停止失败：{0}": "停止失败：{0}",
	停止工作流: "停止工作流",
	停止运行: "停止运行",
	"停止运行（子代理仍在运行）": "停止运行（子代理仍在运行）",
	停用: "停用",
	"停用失败：{0}": "停用失败：{0}",
	允许工作目录外: "允许工作目录外",
	允许手机控制这台电脑: "允许手机控制这台电脑",
	允许访问工作目录以外: "允许访问工作目录以外",
	"允许读写工作目录之外的路径。": "允许读写工作目录之外的路径。",
	先保存工作流再排队: "先保存工作流再排队",
	先保存工作流再运行: "先保存工作流再运行",
	先在左侧选择一个项目: "先在左侧选择一个项目",
	"先在左侧选择一个项目 — 资料库跟随项目。": "先在左侧选择一个项目 — 库跟随项目。",
	"先在左侧选择一个项目 — 资料库跟随项目文件夹。": "先在左侧选择一个项目 — 库跟随项目文件夹。",
	"先提供背景方向，其他区域可继续单独调整。": "先提供背景方向，其他区域可继续单独调整。",
	"先用 read_file 读回这份方案（它在当前项目之外，读到它需要你先申请访问批准），对照仓库现状核对需求与步骤，有出入的地方先记下结论；": "先用 read_file 读回这份方案（它在当前项目之外，读到它需要你先申请访问批准），对照仓库现状核对需求与步骤，有出入的地方先记下结论；",
	"先用 read_file 读回这份方案，对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；": "先用 read_file 读回这份方案，对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；",
	先进入一个项目: "先进入一个项目",
	"先进入一个项目，再操作它的记忆": "先进入一个项目，再操作它的记忆",
	先选一个工作目录: "先选一个工作目录",
	"克制的中性灰阶。": "克制的中性灰阶。",
	"全局上下文。注入顺序：全局 AGENTS.md（优先级 5）→ 项目 AGENTS.md（10）；load_context 的 addition/except 全局叠加到每个工作区。": "全局上下文。注入顺序：全局 AGENTS.md（优先级 5）→ 项目 AGENTS.md（10）；load_context 的 addition/except 全局叠加到每个工作区。",
	全局上下文加载: "全局上下文加载",
	"全局基线适用于所有项目；项目可按同名任务类型覆盖。": "全局基线适用于所有项目；项目可按同名任务类型覆盖。",
	"全局搜索：跨项目查找会话、消息与学习资料。": "全局搜索：跨项目查找会话、消息与学习资料。",
	全局约束: "全局约束",
	"全局规则作为基线；这里只编辑项目覆盖，同名任务类型以项目规则为准。当前合并后 {0} 条。": "全局规则作为基线；这里只编辑项目覆盖，同名任务类型以项目规则为准。当前合并后 {0} 条。",
	全局记忆: "全局记忆",
	"全应用的出口流量走哪里，以及它们信任哪个根证书。": "全应用的出口流量走哪里，以及它们信任哪个根证书。",
	全选: "全选",
	全部: "全部",
	全部删除: "全部删除",
	全部工具: "全部工具",
	全部工具可用: "全部工具可用",
	全部状态: "全部状态",
	全部类型: "全部类型",
	全部角色: "全部角色",
	公式: "公式",
	"六位数字码 5 分钟内有效且只能使用一次": "六位数字码 5 分钟内有效且只能使用一次",
	"共 {0} 个 · 已信任 {1}{2}": "共 {0} 个 · 已信任 {1}{2}",
	"共 {0} 个 · 已启用 {1}": "共 {0} 个 · 已启用 {1}",
	关于与更新: "关于与更新",
	关系: "关系",
	关系图: "关系图",
	关系图例: "关系图例",
	关系图加载中: "关系图加载中",
	关联: "关联",
	关闭: "关闭",
	关闭并保留草稿: "关闭并保留草稿",
	"恢复默认？": "恢复默认？",
	"将清除已发布的主题与当前草稿，无法撤销。": "将清除已发布的主题与当前草稿，无法撤销。",
	"主题文件过大，请检查是否误选了其他文件": "主题文件过大，请检查是否误选了其他文件",
	"关闭 Sub Agent": "关闭 Sub Agent",
	"关闭 {0} 失败": "关闭 {0} 失败",
	"关闭了 {0}": "关闭了 {0}",
	"关闭后工具从工具集移除；启用但 API 地址为空时，调用返回“未配置生图 API”。": "关闭后工具从工具集移除；启用但 API 地址为空时，调用返回“未配置生图 API”。",
	关闭工作流标签: "关闭工作流标签",
	"关闭提示：{0}": "关闭提示：{0}",
	关闭文本预览: "关闭文本预览",
	关闭网格吸附: "关闭网格吸附",
	关闭节点目录: "关闭节点目录",
	"关闭设置？": "关闭设置？",
	关闭详情: "关闭详情",
	关闭详细调整: "关闭详细调整",
	关闭配对码: "关闭配对码",
	关闭面板: "关闭面板",
	关闭预览: "关闭预览",
	其他: "其他",
	其他处理方式: "其他处理方式",
	"其余时间用另一个模式；跨天时段同样有效。": "其余时间用另一个模式；跨天时段同样有效。",
	兼容: "兼容",
	"兼容旧版 AI 节点。": "兼容旧版 AI 节点。",
	"兼容旧版 Python 脚本节点。": "兼容旧版 Python 脚本节点。",
	"兼容旧版分支节点。": "兼容旧版分支节点。",
	"兼容旧版转换节点。": "兼容旧版转换节点。",
	内存中断自动续跑: "内存中断自动续跑",
	内容宽度: "内容宽度",
	"内容（content）": "内容（content）",
	内核配置: "内核配置",
	内置: "内置",
	内置默认: "内置默认",
	"内置：": "内置：",
	写: "写",
	"写下想法…": "写下想法…",
	"写下注释…": "写下注释…",
	"写点什么，助手下次就会读到它。": "写点什么，助手下次就会读到它。",
	"决定工具执行前是否需要你确认。": "决定工具执行前是否需要你确认。",
	"决定模型是否接收图片，以及是否启用推理参数。": "决定模型是否接收图片，以及是否启用推理参数。",
	"准备开干！": "准备开干！",
	几号: "几号",
	出错: "出错",
	分层: "分层",
	"分支 {0}": "分支 {0}",
	"分支（兼容）": "分支（兼容）",
	分段: "分段",
	分组: "分组",
	"分组.{0}": "分组.{0}",
	分组键: "分组键",
	打开项目侧栏: "打开项目侧栏",
	收起项目侧栏: "收起项目侧栏",
	"当前窗口太小，无法分屏": "当前窗口太小，无法分屏",
	切换侧栏: "切换侧栏",
	"切换到 ": "切换到 ",
	"切换前要如何处理当前草稿？": "切换前要如何处理当前草稿？",
	切换右侧栏: "切换右侧栏",
	切换模式: "切换模式",
	"切换模式，当前 {0}": "切换模式，当前 {0}",
	"列出 {0}": "列出 {0}",
	列出目录: "列出目录",
	列表视图: "列表视图",
	刚刚: "刚刚",
	刚刚打开: "刚刚打开",
	创建: "创建",
	"创建 {0}": "创建 {0}",
	"创建一个模型组来整理所有供应商下的模型。": "创建一个模型组来整理所有供应商下的模型。",
	创建中: "创建中",
	"创建中…": "创建中…",
	创建了: "创建了",
	创建你的第一个文件夹: "创建你的第一个文件夹",
	创建分组来整理常用模型: "创建分组来整理常用模型",
	"创建失败：{0}": "创建失败：{0}",
	创建定时任务: "创建定时任务",
	创建技能: "创建技能",
	创建文件: "创建文件",
	创建文件夹: "创建文件夹",
	"创建文件夹，整理资料库中的方案。": "创建文件夹，整理库中的方案。",
	创建项目: "创建项目",
	删: "删",
	删除: "删除",
	"删除 ": "删除 ",
	"删除 Hook？": "删除 Hook？",
	"删除 {0}": "删除 {0}",
	"删除 {0} 行": "删除 {0} 行",
	"删除会话及历史？": "删除会话及历史？",
	"删除供应商及其模型配置？": "删除供应商及其模型配置？",
	删除全部队列项和历史: "删除全部队列项和历史",
	删除内容: "删除内容",
	"删除子代理 ": "删除子代理 ",
	删除容器及其内容: "删除容器及其内容",
	删除已结束历史: "删除已结束历史",
	删除待发送内容: "删除待发送内容",
	"删除技能 {0}": "删除技能 {0}",
	"删除技能及目录？": "删除技能及目录？",
	删除文件夹: "删除文件夹",
	"删除文件夹（含里面全部条目）": "删除文件夹（含里面全部条目）",
	删除方案: "删除方案",
	删除标记: "删除标记",
	"删除模型组（模型保留）？": "删除模型组（模型保留）？",
	"删除模型配置？": "删除模型配置？",
	删除此消息及之后内容: "删除此消息及之后内容",
	删除此轮及之后内容: "删除此轮及之后内容",
	删除组: "删除组",
	"删除角色分配 {0}": "删除角色分配 {0}",
	删除记忆: "删除记忆",
	删除连线: "删除连线",
	"删除选中元素（{0}）": "删除选中元素（{0}）",
	删除项目: "删除项目",
	"删除项目及会话记录？": "删除项目及会话记录？",
	刷新: "刷新",
	"刷新中…": "刷新中…",
	刷新人工任务: "刷新人工任务",
	刷新成果库: "刷新成果库",
	刷新激活状态: "刷新激活状态",
	刷新笔记文件树: "刷新笔记文件树",
	刷新进程列表: "刷新进程列表",
	刷新队列: "刷新队列",
	前置: "前置",
	剪切: "剪切",
	加入队列: "加入队列",
	加粗: "加粗",
	"加载 {0} 失败：{1}": "加载 {0} 失败：{1}",
	加载中: "加载中",
	"加载中...": "加载中...",
	"加载中…": "加载中…",
	"加载失败：": "加载失败：",
	"加载失败：{0}": "加载失败：{0}",
	加载技能: "加载技能",
	"加载技能 · {0}": "加载技能 · {0}",
	加载类型: "加载类型",
	助手回复: "助手回复",
	勾选后从成果库移除: "勾选后从成果库移除",
	匹配器: "匹配器",
	"匹配这些主机的请求将直连，不经过 HTTP 代理；命令工具按同一份规则写入 NO_PROXY。 多个规则用英文逗号分隔。": "匹配这些主机的请求将直连，不经过 HTTP 代理；命令工具按同一份规则写入 NO_PROXY。 多个规则用英文逗号分隔。",
	单次: "单次",
	"单次 (single)": "单次 (single)",
	"单次 · {0}": "单次 · {0}",
	单步调试: "单步调试",
	"单步运行中…": "单步运行中…",
	卸载: "卸载",
	"卸载插件及目录？": "卸载插件及目录？",
	历史: "历史",
	"压缩保留最近 Step 数": "压缩保留最近 Step 数",
	压缩后: "压缩后",
	压缩未完成: "压缩未完成",
	原上下文已保留: "原上下文已保留",
	"原上下文已保留 · {0}": "原上下文已保留 · {0}",
	原始配置: "原始配置",
	"原文已变化或暂未加载，无法准确定位。": "原文已变化或暂未加载，无法准确定位。",
	"原模型「{0}」已不可用，已改用「{1}」": "原模型「{0}」已不可用，已改用「{1}」",
	去登录: "去登录",
	参数: "参数",
	双击打开: "双击打开",
	双击文本预览: "双击文本预览",
	"发现新版本 v": "发现新版本 v",
	"发现新版本 v{0}": "发现新版本 v{0}",
	"发现新版本 v{0}，点击下载": "发现新版本 v{0}，点击下载",
	"发现新版本 v{0}，点击打开下载页": "发现新版本 v{0}，点击打开下载页",
	发现新版本时会在顶部显示提示条: "发现新版本时会在顶部显示提示条",
	发送: "发送",
	取消: "取消",
	取消下载: "取消下载",
	取消任务: "取消任务",
	取消固定右侧栏: "取消固定右侧栏",
	取消固定左侧栏: "取消固定左侧栏",
	"取消失败：{0}": "取消失败：{0}",
	取消收藏: "取消收藏",
	"取消收藏：{0}": "取消收藏：{0}",
	"取消暴露为 Agent 工具": "取消暴露为 Agent 工具",
	取消更新: "取消更新",
	取消置顶: "取消置顶",
	"取消运行 {0}": "取消运行 {0}",
	"取消选择 {0}": "取消选择 {0}",
	"只属于「{0}」的记忆 — 模型在会话里读它，你在这里整理它。": "只属于「{0}」的记忆 — 模型在会话里读它，你在这里整理它。",
	"只改变背景板，聊天区、输入栏和控件保持中性。": "只改变背景板，聊天区、输入栏和控件保持中性。",
	可用模式: "可用模式",
	可用至: "可用至",
	"可选。填写 PEM 根证书路径后，模型请求以它为信任根，并以 SSL_CERT_FILE、NODE_EXTRA_CA_CERTS 等变量注入 MCP 与命令工具；留空则使用系统信任链。": "可选。填写 PEM 根证书路径后，模型请求以它为信任根，并以 SSL_CERT_FILE、NODE_EXTRA_CA_CERTS 等变量注入 MCP 与命令工具；留空则使用系统信任链。",
	"可选：自然语言格式说明": "可选：自然语言格式说明",
	右侧工具: "右侧工具",
	右侧工具栏: "右侧工具栏",
	合并: "合并",
	"合并多个输入，取首个有效值。": "合并多个输入，取首个有效值。",
	"同一主题在两种模式下保持不同的明暗气质。": "同一主题在两种模式下保持不同的明暗气质。",
	同步项目: "同步项目",
	名称: "名称",
	名称不能包含路径分隔符: "名称不能包含路径分隔符",
	"后端进程已停止响应（可能已崩溃）。请重启应用以恢复。": "后端进程已停止响应（可能已崩溃）。请重启应用以恢复。",
	"向 Sub Agent 发送消息...": "向 Sub Agent 发送消息...",
	"向 {0} 发送了消息": "向 {0} 发送了消息",
	"向 {0} 发送消息失败": "向 {0} 发送消息失败",
	向下调整高度: "向下调整高度",
	"向供应商 API 发送的模型标识。": "向供应商 API 发送的模型标识。",
	向右调整宽度: "向右调整宽度",
	启动时自动检查更新: "启动时自动检查更新",
	启用: "启用",
	"启用 generate_image 工具": "启用 generate_image 工具",
	启用了: "启用了",
	"启用后 generate_image 工具才会上传工具集；未启用时调用会被拦截。": "启用后 generate_image 工具才会上传工具集；未启用时调用会被拦截。",
	启用或关闭生图工具: "启用或关闭生图工具",
	"启用技能 {0}": "启用技能 {0}",
	启用推理预算: "启用推理预算",
	"启用插件 {0}": "启用插件 {0}",
	命中: "命中",
	命令: "命令",
	"命令 ": "命令 ",
	"命令 {0}": "命令 {0}",
	"命令…（curl/git/ffmpeg 等）": "命令…（curl/git/ffmpeg 等）",
	命令行: "命令行",
	命令输出: "命令输出",
	回到子代理最新: "回到子代理最新",
	回到最新: "回到最新",
	回到最新消息: "回到最新消息",
	回到编辑: "回到编辑",
	回滚: "回滚",
	"固定 revision": "固定 revision",
	固定右侧栏: "固定右侧栏",
	固定左侧栏: "固定左侧栏",
	图标: "图标",
	图标色彩: "图标色彩",
	图片: "图片",
	"图片加载失败：{0}": "图片加载失败：{0}",
	"图片暂时取不到，重试": "图片暂时取不到，重试",
	图谱: "图谱",
	"在 LamTools 手机端输入此数字": "在 LamTools 手机端输入此数字",
	"在会话里让助手写下记忆，它就会出现在这里。": "在会话里让助手写下记忆，它就会出现在这里。",
	"在当前能力范围内自动批准（工作目录外仍会确认）": "在当前能力范围内自动批准（工作目录外仍会确认）",
	在线: "在线",
	"在聊天里说出你的想法，助手会一边问一边把方案写进「": "在聊天里说出你的想法，助手会一边问一边把方案写进「",
	在里面新建文件夹: "在里面新建文件夹",
	在里面新建记忆: "在里面新建记忆",
	处理中: "处理中",
	"处理中…": "处理中…",
	处理器类型: "处理器类型",
	处理您的日常任务: "处理您的日常任务",
	处理方式: "处理方式",
	备注: "备注",
	复位: "复位",
	复制: "复制",
	复制代码: "复制代码",
	复制回复: "复制回复",
	复制失败: "复制失败",
	"复制失败：当前环境无法访问剪贴板": "复制失败：当前环境无法访问剪贴板",
	"复制完整 ID": "复制完整 ID",
	"复制完整会话 ID": "复制完整会话 ID",
	复制数字码: "复制数字码",
	复制消息: "复制消息",
	复制路径: "复制路径",
	外观: "外观",
	外观模式: "外观模式",
	"外部搜索内核（subprocess / http）": "外部搜索内核（subprocess / http）",
	多模态: "多模态",
	"多模态（支持图片）": "多模态（支持图片）",
	大纲: "大纲",
	失败: "失败",
	"如 AGENTS.md / CONTEXT.md": "如 AGENTS.md / CONTEXT.md",
	"如 gpt-image-1 / flux 等，留空使用服务端默认": "如 gpt-image-1 / flux 等，留空使用服务端默认",
	"如 my-skill（字母/数字/._-）": "如 my-skill（字母/数字/._-）",
	"如需接入独立搜索工具（如 baidu-serp-api、SearXNG、openserp 等），在原始配置中扩展": "如需接入独立搜索工具（如 baidu-serp-api、SearXNG、openserp 等），在原始配置中扩展",
	"如：我的 DeepSeek": "如：我的 DeepSeek",
	委派子代理: "委派子代理",
	"委派子代理：{0}": "委派子代理：{0}",
	子代理: "子代理",
	"子代理 (agent)": "子代理 (agent)",
	"子代理 {0}": "子代理 {0}",
	子代理委派策略: "子代理委派策略",
	子代理资源统计: "子代理资源统计",
	子代理运行中: "子代理运行中",
	"子代理运行中：{0}": "子代理运行中：{0}",
	子层: "子层",
	子工作流: "子工作流",
	子文档: "子文档",
	"字段，例如：": "字段，例如：",
	字节读取完成: "字节读取完成",
	学习: "学习",
	"学习、探索、温习": "学习、探索、温习",
	学科: "学科",
	"安全网关已启动；LAN 使用 Noise 加密，公网连接通过自托管 Relay。": "安全网关已启动；LAN 使用 Noise 加密，公网连接通过自托管 Relay。",
	安全边界: "安全边界",
	安装: "安装",
	"安装中…": "安装中…",
	安装依赖: "安装依赖",
	安装包约: "安装包约",
	"安装完成后 Sunday 会自动重新打开。": "安装完成后 Sunday 会自动重新打开。",
	安装成功: "安装成功",
	"安装成功：{0}": "安装成功：{0}",
	安装插件: "安装插件",
	"完全编辑、自动批准，并允许访问工作目录外": "完全编辑、自动批准，并允许访问工作目录外",
	完全访问: "完全访问",
	完全访问已包含: "完全访问已包含",
	"完全访问模式会临时允许访问工作目录之外的路径。": "完全访问模式会临时允许访问工作目录之外的路径。",
	完成: "完成",
	完整归档: "完整归档",
	"完整归档导出失败：{0}": "完整归档导出失败：{0}",
	"完整归档已保存：{0}": "完整归档已保存：{0}",
	"完整归档正在准备中，请稍候。": "完整归档正在准备中，请稍候。",
	"官方发现与 Relay 必须登录": "官方发现与 Relay 必须登录",
	官方模板: "官方模板",
	定时任务: "定时任务",
	"定时任务 › {0}": "定时任务 › {0}",
	"定时任务 › 新建任务": "定时任务 › 新建任务",
	"定时任务是一句交给 Agent 的长期指令：到点它会自己开工，跑完把结果留在会话里。 点右上角「创建定时任务」，或直接在聊天里说「每天九点把 XX 做一遍」。": "定时任务是一句交给 Agent 的长期指令：到点它会自己开工，跑完把结果留在会话里。 点右上角「创建定时任务」，或直接在聊天里说「每天九点把 XX 做一遍」。",
	定时任务模板: "定时任务模板",
	定时切换: "定时切换",
	实时: "实时",
	字幕暗底: "字幕暗底",
	"未能保存字幕暗底。": "未能保存字幕暗底。",
	实时模式设置: "实时模式设置",
	"实时模式下一次模型请求生效，不影响普通聊天。": "实时模式下一次模型请求生效，不影响普通聊天。",
	留空使用默认行为: "留空使用默认行为",
	"无法读取实时模式设置。": "无法读取实时模式设置。",
	"无法保存实时模式设置。": "无法保存实时模式设置。",
	实时预览: "实时预览",
	实测: "实测",
	审批: "审批",
	容器内没有可选元素: "容器内没有可选元素",
	宽松: "宽松",
	密码: "密码",
	对话: "对话",
	导入: "导入",
	"导入 JSON": "导入 JSON",
	"导入失败：{0}": "导入失败：{0}",
	导入工作流: "导入工作流",
	导出: "导出",
	"导出失败（{0}）": "导出失败（{0}）",
	"导出失败：{0}": "导出失败：{0}",
	将移除此处的: "将移除此处的",
	"将丢弃：{items}。已完成的工具结果会保留，终止后不能继续。": "将丢弃：{items}。已完成的工具结果会保留，终止后不能继续。",
	"尚未启动 Sub Agent": "尚未启动 Sub Agent",
	"尚未生成配对码。": "尚未生成配对码。",
	尚未登录服务器账号: "尚未登录服务器账号",
	尚未评估: "尚未评估",
	尚未连接: "尚未连接",
	"尚未配对手机。": "尚未配对手机。",
	尝试: "尝试",
	就绪: "就绪",
	局域网: "局域网",
	"局部图超过建议范围（{0} 节点 / {1} 条关系），已保持分页；当前布局在主线程分层计算。": "局部图超过建议范围（{0} 节点 / {1} 条关系），已保持分页；当前布局在主线程分层计算。",
	展开: "展开",
	搜索图层: "搜索图层",
	没有匹配的图层: "没有匹配的图层",
	吸附: "吸附",
	辅助线: "辅助线",
	父级: "父级",
	尺寸: "尺寸",
	宽度: "宽度",
	高度: "高度",
	填充: "填充",
	内容适配: "内容适配",
	固定值: "固定值",
	未设置: "未设置",
	最小: "最小",
	最大: "最大",
	背景透明度: "背景透明度",
	图片格式无法识别: "图片格式无法识别",
	"SVG 不允许包含脚本": "SVG 不允许包含脚本",
	"展开 ": "展开 ",
	"展开 {0}": "展开 {0}",
	"展开{0}分区": "展开{0}分区",
	展开全部会话: "展开全部会话",
	"展开另外 {0} 个会话": "展开另外 {0} 个会话",
	展开最近会话: "展开最近会话",
	展开运行详情: "展开运行详情",
	工作业务: "工作业务",
	工作区: "工作区",
	"工作区域保持纯色，颜色只用于控件层级。": "工作区域保持纯色，颜色只用于控件层级。",
	工作台: "工作台",
	"工作根目录：": "工作根目录：",
	工作模式列表: "工作模式列表",
	工作模式详情: "工作模式详情",
	工作流: "工作流",
	工作流不存在: "工作流不存在",
	工作流名称: "工作流名称",
	工作流对话: "工作流对话",
	工作流有未保存修改: "工作流有未保存修改",
	工作流检查器: "工作流检查器",
	工作流画布: "工作流画布",
	工作流画布操作: "工作流画布操作",
	工作流缩略图: "工作流缩略图",
	工作流节点操作: "工作流节点操作",
	工作流节点目录: "工作流节点目录",
	工作流触发器与激活: "工作流触发器与激活",
	工作流资源: "工作流资源",
	工作流运行输入: "工作流运行输入",
	工作流连线操作: "工作流连线操作",
	工作流队列与历史: "工作流队列与历史",
	工作环境: "工作环境",
	"工作环境：{0}": "工作环境：{0}",
	工作目录: "工作目录",
	"工作目录外的读写与命令行访问会先征求你的确认，批准后本次执行。": "工作目录外的读写与命令行访问会先征求你的确认，批准后本次执行。",
	工作目录外访问: "工作目录外访问",
	"工作目录外访问设置保存失败，已回滚：{0}": "工作目录外访问设置保存失败，已回滚：{0}",
	工作目录外需确认: "工作目录外需确认",
	工具: "工具",
	"工具 {0} 不可用：请求了当前环境没有注册的工具。": "工具 {0} 不可用：请求了当前环境没有注册的工具。",
	工具不可用: "工具不可用",
	"工具不可用：{0}": "工具不可用：{0}",
	工具列表: "工具列表",
	工具执行前请求批准: "工具执行前请求批准",
	工具模式: "工具模式",
	工具调用: "工具调用",
	工具集: "工具集",
	左对齐: "左对齐",
	已中断: "已中断",
	"已从此处创建分叉会话；仅复制对话历史，未复制工作区或运行时状态。": "已从此处创建分叉会话；仅复制对话历史，未复制工作区或运行时状态。",
	已保存: "已保存",
	"已保存，重启后端后生效。": "已保存，重启后端后生效。",
	"已保存：{0}": "已保存：{0}",
	"已保留本地修改，正在重试保存…": "已保留本地修改，正在重试保存…",
	已信任: "已信任",
	已修改: "已修改",
	已停用: "已停用",
	"已停用。": "已停用。",
	已停用触发器: "已停用触发器",
	已允许: "已允许",
	已关闭: "已关闭",
	已创建任务: "已创建任务",
	"已创建：{0}": "已创建：{0}",
	"已删除此轮及之后的对话；文件与成果保持不变。": "已删除此轮及之后的对话；文件与成果保持不变。",
	"已加入队列：{0}": "已加入队列：{0}",
	已压缩: "已压缩",
	"已发布 v": "已发布 v",
	已取消: "已取消",
	"已取消完整归档导出。": "已取消完整归档导出。",
	已取消暴露: "已取消暴露",
	已取消队列运行: "已取消队列运行",
	已启用: "已启用",
	已复制: "已复制",
	"已复制 {0} 个元素": "已复制 {0} 个元素",
	"已复制完整会话 ID": "已复制完整会话 ID",
	已失联: "已失联",
	已完成: "已完成",
	"已完成|已失败|已中断|已取消": "已完成|已失败|已中断|已取消",
	"已导入：{0}": "已导入：{0}",
	"已导出工作流 JSON": "已导出工作流 JSON",
	"已导出：{0}": "已导出：{0}",
	已就绪: "已就绪",
	"已就绪 · 已配置密钥": "已就绪 · 已配置密钥",
	已开启: "已开启",
	已截断: "已截断",
	已打开: "已打开",
	已收藏: "已收藏",
	"已新增触发器，请填写配置后保存。": "已新增触发器，请填写配置后保存。",
	"已是最新版本（v": "已是最新版本（v",
	"内部测试版，已跳过应用内更新检查（请用 update-constant.ps1 更新）": "内部测试版，已跳过应用内更新检查（请用 update-constant.ps1 更新）",
	已暂停: "已暂停",
	"已暂停（单步）": "已暂停（单步）",
	已暴露: "已暴露",
	"已暴露：{0}": "已暴露：{0}",
	"已替换并激活。": "已替换并激活。",
	已替换并激活触发器: "已替换并激活触发器",
	已标记: "已标记",
	"已添加 {0} 个目录": "已添加 {0} 个目录",
	"已添加节点：{0}": "已添加节点：{0}",
	"已清理 {0} 个队列/历史项": "已清理 {0} 个队列/历史项",
	"已激活。": "已激活。",
	已激活触发器: "已激活触发器",
	已登录: "已登录",
	已禁用: "已禁用",
	已移除: "已移除",
	"已粘贴 {0} 个元素": "已粘贴 {0} 个元素",
	已获取: "已获取",
	已设为默认模型: "已设为默认模型",
	已评估但未通过: "已评估但未通过",
	"已读取：{0}": "已读取：{0}",
	"已调用{0}个工具…": "已调用{0}个工具…",
	已跳过: "已跳过",
	已运行: "已运行",
	已连接: "已连接",
	已退出: "已退出",
	已选: "已选",
	已选中容器: "已选中容器",
	"已通过，掌握{0}": "已通过，掌握{0}",
	已配对移动设备: "已配对移动设备",
	已配对设备: "已配对设备",
	"已配置（留空保持原密钥）": "已配置（留空保持原密钥）",
	已采用远端版本: "已采用远端版本",
	"已重命名：{0}": "已重命名：{0}",
	已锁定区域: "已锁定区域",
	布局: "布局",
	带输入运行: "带输入运行",
	常量: "常量",
	常量值: "常量值",
	"并发 {0}": "并发 {0}",
	并发上限: "并发上限",
	库根: "库根",
	应用: "应用",
	建议: "建议",
	建议模型: "建议模型",
	"建议模型 {0}": "建议模型 {0}",
	开启: "开启",
	"开启后生成设备身份和一次性六位数字配对码。": "开启后生成设备身份和一次性六位数字配对码。",
	开启手机控制: "开启手机控制",
	开启网格吸附: "开启网格吸附",
	开始: "开始",
	开始使用: "开始使用",
	"开始前需要配置一个模型供应商，让 Agent 能思考与回复。": "开始前需要配置一个模型供应商，让 Agent 能思考与回复。",
	"开始时间（可选）": "开始时间（可选）",
	开始配置: "开始配置",
	开工: "开工",
	引导: "引导",
	引擎: "引擎",
	引用: "引用",
	"引用外部工作流，iterate 控制执行模式": "引用外部工作流，iterate 控制执行模式",
	归到文件夹: "归到文件夹",
	归属此账号的设备: "归属此账号的设备",
	"当主模型为文本模型且需要理解图片/视频等附件时，能力提示词会引导主 Agent 用此模型委派 sub_agent 查看。仅显示已声明": "当主模型为文本模型且需要理解图片/视频等附件时，能力提示词会引导主 Agent 用此模型委派 sub_agent 查看。仅显示已声明",
	当前主题: "当前主题",
	当前会话: "当前会话",
	当前会话可临时切换: "当前会话可临时切换",
	当前会话说明: "当前会话说明",
	"当前使用内置默认：{0}": "当前使用内置默认：{0}",
	当前供应商: "当前供应商",
	"当前全局基线：{0}": "当前全局基线：{0}",
	当前六位数字配对码: "当前六位数字配对码",
	当前六位配对码: "当前六位配对码",
	"当前内核：{0}": "当前内核：{0}",
	当前显示: "当前显示",
	"当前未配置 Relay，手机无法仅凭数字码发现这台电脑；请先配置远程中转服务。": "当前未配置 Relay，手机无法仅凭数字码发现这台电脑；请先配置远程中转服务。",
	"当前来源：全局配置": "当前来源：全局配置",
	"当前来源：内置默认（未配置全局 guide）": "当前来源：内置默认（未配置全局 guide）",
	"当前来源：继承全局 / 内置默认（未配置项目级 guide）": "当前来源：继承全局 / 内置默认（未配置项目级 guide）",
	"当前来源：项目配置": "当前来源：项目配置",
	当前桌面工作环境: "当前桌面工作环境",
	当前模型组: "当前模型组",
	当前模式: "当前模式",
	当前模式由插件提供: "当前模式由插件提供",
	"当前步骤：第 {0} 步，{1}，{2}": "当前步骤：第 {0} 步，{1}，{2}",
	"当前没有 checklist": "当前没有 checklist",
	当前没有可分叉的会话: "当前没有可分叉的会话",
	当前没有可回退的会话: "当前没有可回退的会话",
	"当前没有可用的项目，无法打开文件": "当前没有可用的项目，无法打开文件",
	当前没有可编辑的会话: "当前没有可编辑的会话",
	当前没有排队运行: "当前没有排队运行",
	"当前没有项目覆盖，沿用全局基线；同名任务类型新增项目规则后将由项目覆盖。当前生效 {0} 条。": "当前没有项目覆盖，沿用全局基线；同名任务类型新增项目规则后将由项目覆盖。当前生效 {0} 条。",
	当前版本: "当前版本",
	"当前版本与软件更新（优先读取官网更新清单，官网不可达时回退 GitHub Releases）。": "当前版本与软件更新（优先读取官网更新清单，官网不可达时回退 GitHub Releases）。",
	"当前环境不支持拖拽安装（请使用 Release URL 粘贴安装）": "当前环境不支持拖拽安装（请使用 Release URL 粘贴安装）",
	当前环境不支持文件导出: "当前环境不支持文件导出",
	当前环境不支持文件选择: "当前环境不支持文件选择",
	当前环境不支持附件选择: "当前环境不支持附件选择",
	"当前笔记没有保存处理，修改仍保留。": "当前笔记没有保存处理，修改仍保留。",
	当前组: "当前组",
	"当前继承全局有效策略：{0}": "当前继承全局有效策略：{0}",
	当前计划: "当前计划",
	当前账号: "当前账号",
	"当前选择：{0}": "当前选择：{0}",
	当前配对码: "当前配对码",
	当前队列: "当前队列",
	当前项目: "当前项目",
	"当前项目没有本地覆盖。": "当前项目没有本地覆盖。",
	"当前项目覆盖：{0}": "当前项目覆盖：{0}",
	"当前项目还没有可用会话。新建会话后即可开始工作。": "当前项目还没有可用会话。新建会话后即可开始工作。",
	当前默认状态: "当前默认状态",
	待你选择: "待你选择",
	待处理: "待处理",
	待处理项: "待处理项",
	待定: "待定",
	待审核: "待审核",
	待接入: "待接入",
	待评定: "待评定",
	待配置: "待配置",
	"待配置 · 缺少 API Key": "待配置 · 缺少 API Key",
	循环: "循环",
	"循环 (loop)": "循环 (loop)",
	必填: "必填",
	"必须与所选供应商的 API 基础 URL 一致。": "必须与所选供应商的 API 基础 URL 一致。",
	快捷操作: "快捷操作",
	快速开始: "快速开始",
	思索: "思索",
	思考: "思考",
	"思考中…": "思考中…",
	"思考了{0}s": "思考了{0}s",
	思考了一会: "思考了一会",
	思考模式: "思考模式",
	思考等级: "思考等级",
	思考等级选项: "思考等级选项",
	恢复: "恢复",
	"恢复 {0}": "恢复 {0}",
	恢复到成果库: "恢复到成果库",
	恢复默认: "恢复默认",
	"想了解什么？": "想了解什么？",
	"想如何整理笔记…": "想如何整理笔记…",
	"想学什么…": "想学什么…",
	成员: "成员",
	成果: "成果",
	成果列表: "成果列表",
	成果库: "成果库",
	成果筛选: "成果筛选",
	"我想学{0}，给我讲一下": "我想学{0}，给我讲一下",
	"或粘贴 GitHub Release URL：": "或粘贴 GitHub Release URL：",
	截止: "截止",
	"所选目录在工作区之外，已保留绝对路径": "所选目录在工作区之外，已保留绝对路径",
	手动: "手动",
	手动触发无需排程: "手动触发无需排程",
	手动运行: "手动运行",
	"手机做方案，电脑开工：方案先存在手机上，桌面端导入后即可核对并开始执行。 自动送达（账号直传）尚未接入，先用导出／导入这一步。": "手机做方案，电脑开工：方案先存在手机上，桌面端导入后即可核对并开始执行。 自动送达（账号直传）尚未接入，先用导出／导入这一步。",
	手机控制: "手机",
	"手机控制命令将在桌面 Tauri 运行时启用": "手机控制命令将在桌面 Tauri 运行时启用",
	"手机控制命令将在桌面 Tauri 运行时启用。": "手机控制命令将在桌面 Tauri 运行时启用。",
	手机控制未能启动: "手机控制未能启动",
	"手机提交数字码后，Relay 只解析连接元数据；真正的配对认证和会话数据仍通过 Noise 加密隧道完成。": "手机提交数字码后，Relay 只解析连接元数据；真正的配对认证和会话数据仍通过 Noise 加密隧道完成。",
	"手机端还没有接入记忆目录：在会话里让助手用记忆工具整理，或连上桌面端在这里浏览。": "手机端还没有接入记忆目录：在会话里让助手用记忆工具整理，或连上桌面端在这里浏览。",
	手机配对: "手机配对",
	打开: "打开",
	"打开 ": "打开 ",
	"打开 {0}": "打开 {0}",
	"打开 {0} 的项目记忆": "打开 {0} 的项目记忆",
	"打开「{0}」失败：{1}": "打开「{0}」失败：{1}",
	"打开会话 {0}": "打开会话 {0}",
	打开右侧面板: "打开右侧面板",
	"打开后阻止系统进入空闲休眠（手动睡眠、合盖休眠不受影响），长任务不会被中断。": "打开后阻止系统进入空闲休眠（手动睡眠、合盖休眠不受影响），长任务不会被中断。",
	"打开后，模型的提问卡超过 5 分钟无人回答，会按「用户跳过」回传，本轮继续往下走。 需要你授权的审批卡不受影响，会一直等你处理。": "打开后，模型的提问卡超过 5 分钟无人回答，会按「用户跳过」回传，本轮继续往下走。 需要你授权的审批卡不受影响，会一直等你处理。",
	"打开完整设置（账号与设备）": "打开完整设置（账号与设备）",
	打开工作区: "打开工作区",
	打开左侧会话栏: "打开左侧会话栏",
	"打开快捷操作，当前模式 {0}": "打开快捷操作，当前模式 {0}",
	打开文件夹: "打开文件夹",
	"打开文件夹 {0}": "打开文件夹 {0}",
	打开的工作流: "打开的工作流",
	"打开笔记 {0}": "打开笔记 {0}",
	打开视窗: "打开视窗",
	打开账号与设备: "打开账号与设备",
	打开附件失败: "打开附件失败",
	"打开附件选择器失败：{0}": "打开附件选择器失败：{0}",
	"打开项目 {0}": "打开项目 {0}",
	执行: "执行",
	"执行 Python 脚本，并通过端口传递变量。": "执行 Python 脚本，并通过端口传递变量。",
	执行中: "执行中",
	执行前显示给用户的状态文字: "执行前显示给用户的状态文字",
	"执行动作？": "执行动作？",
	执行步骤: "执行步骤",
	"执行进度：{0}": "执行进度：{0}",
	扩展: "扩展",
	扩展提示: "扩展提示",
	"扩展自身的审批等级与 hard block 由各自的管理入口负责。": "扩展自身的审批等级与 hard block 由各自的管理入口负责。",
	"扫描中…": "扫描中…",
	扫描目录: "扫描目录",
	批准: "批准",
	技能: "技能",
	"技能加载后 Agent 应遵循的完整指引……": "技能加载后 Agent 应遵循的完整指引……",
	把这份方案交给当前会话执行: "把这份方案交给当前会话执行",
	折叠: "折叠",
	"折叠 {0}": "折叠 {0}",
	"折叠{0}分区": "折叠{0}分区",
	折叠最近会话: "折叠最近会话",
	拍摄一张新照片: "拍摄一张新照片",
	拒绝: "拒绝",
	"拖动 {0} 模块排序": "拖动 {0} 模块排序",
	拖动排序: "拖动排序",
	拖动调整宽度: "拖动调整宽度",
	拖动调整宽高: "拖动调整宽高",
	拖动调整高度: "拖动调整高度",
	"拖拽 .zip 文件到此处安装": "拖拽 .zip 文件到此处安装",
	拖拽到这里上传: "拖拽到这里上传",
	指令: "指令",
	"指令…": "指令…",
	指标: "指标",
	按供应商: "按供应商",
	按供应商分类的模型: "按供应商分类的模型",
	"按修改时间（新到旧）": "按修改时间（新到旧）",
	按名称: "按名称",
	"按工作流 input_params 传入": "按工作流 input_params 传入",
	"按条件选择后续分支。": "按条件选择后续分支。",
	按清单使用工具: "按清单使用工具",
	按状态筛选: "按状态筛选",
	按类型筛选: "按类型筛选",
	按组: "按组",
	按组分类的模型: "按组分类的模型",
	"按组新增模型时必须填写 API 基础 URL": "按组新增模型时必须填写 API 基础 URL",
	按角色筛选: "按角色筛选",
	"按计划运行任务，或在需要时随时执行。": "按计划运行任务，或在需要时随时执行。",
	"换个关键词再试。": "换个关键词再试。",
	换个关键词试试: "换个关键词试试",
	排队: "排队",
	消息发送: "消息发送",
	直接引导: "直接引导",
	"Enter 发送方式": "Enter 发送方式",
	"打开时直接按 Enter 会把消息立即交给当前回合；关闭时直接按 Enter 先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种。会话空闲时两个键都开新回合，两个键都不会改动已排队的项。": "打开时直接按 Enter 会把消息立即交给当前回合；关闭时直接按 Enter 先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种。会话空闲时两个键都开新回合，两个键都不会改动已排队的项。",
	"Enter 直接引导": "Enter 直接引导",
	"当前：Enter 直接引导，Ctrl+Enter 排队": "当前：Enter 直接引导，Ctrl+Enter 排队",
	"当前：Enter 排队，Ctrl+Enter 直接引导": "当前：Enter 排队，Ctrl+Enter 直接引导",
	"会话正在运行时发送消息的去向：直接引导会把消息立即交给当前回合；排队会先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种，且两个键都不会改动已排队的项。": "会话正在运行时发送消息的去向：直接引导会把消息立即交给当前回合；排队会先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种，且两个键都不会改动已排队的项。",
	"排队项，可拖拽调整顺序": "排队项，可拖拽调整顺序",
	拖拽调整顺序: "拖拽调整顺序",
	"排队失败：{0}": "排队失败：{0}",
	"排除的默认上下文文件（except）": "排除的默认上下文文件（except）",
	接口类型: "接口类型",
	无匹配结果: "无匹配结果",
	部署名称: "部署名称",
	填写服务商控制台中的部署名称: "填写服务商控制台中的部署名称",
	需填写接口地址: "需填写接口地址",
	请将接口地址中的占位符替换为实际值: "请将接口地址中的占位符替换为实际值",
	请填写部署名称: "请填写部署名称",
	接口类型与适配参数: "接口类型与适配参数",
	"接收 {0} 消息失败": "接收 {0} 消息失败",
	"接收工作流输入。": "接收工作流输入。",
	控件: "控件",
	控制: "控制",
	"控制文件操作的默认范围；更高风险的规则仍由 Sunday 强制执行。": "控制文件操作的默认范围；更高风险的规则仍由 Sunday 强制执行。",
	"控制新会话的默认权限；当前任务可以在输入框中临时调整。": "控制新会话的默认权限；当前任务可以在输入框中临时调整。",
	"控制模型能看到哪些工具，以及工具在思索 / 执行模式下的暴露方式。": "控制模型能看到哪些工具，以及工具在思索 / 执行模式下的暴露方式。",
	"控制过程行前的常规、运行与完成图标；等待和错误仍使用状态色。": "控制过程行前的常规、运行与完成图标；等待和错误仍使用状态色。",
	推理: "推理",
	推理预算: "推理预算",
	"描述（description）": "描述（description）",
	提交: "提交",
	"提交中…": "提交中…",
	"提交数据必须是 JSON 对象": "提交数据必须是 JSON 对象",
	"提交数据必须是有效 JSON": "提交数据必须是有效 JSON",
	"提交数据（JSON）": "提交数据（JSON）",
	提示文本: "提示文本",
	提示文本不能为空: "提示文本不能为空",
	提问: "提问",
	提问自动继续: "提问自动继续",
	插件: "插件",
	"插件 = 工具 / 技能 / Hooks / MCP 的统一安装单元。内置插件可禁用、不可卸载；每个插件按平台分类（通用 / 桌面端专用 / 移动端专用），本机只列出适用的部分。": "插件 = 工具 / 技能 / Hooks / MCP 的统一安装单元。内置插件可禁用、不可卸载；每个插件按平台分类（通用 / 桌面端专用 / 移动端专用），本机只列出适用的部分。",
	"插件与 MCP": "插件与 MCP",
	"插件与 MCP 的 hard block 不能从此页解除。": "插件与 MCP 的 hard block 不能从此页解除。",
	更多插件: "更多插件",
	在分屏中打开: "在分屏中打开",
	在右侧分屏中打开: "在右侧分屏中打开",
	在下方分屏中打开: "在下方分屏中打开",
	插件分区: "插件分区",
	插件功能不可用: "插件功能不可用",
	插件未返回有效数据: "插件未返回有效数据",
	"插件目录或 .zip 路径": "插件目录或 .zip 路径",
	"插值）": "插值）",
	"插入 Callout": "插入 Callout",
	"插入 Mermaid 图": "插入 Mermaid 图",
	插入代码块: "插入代码块",
	插入公式: "插入公式",
	插入引用: "插入引用",
	插入表格: "插入表格",
	搜索: "搜索",
	"搜索 {0}": "搜索 {0}",
	"搜索不可用：{0}": "搜索不可用：{0}",
	"搜索中…": "搜索中…",
	"搜索了{0}次": "搜索了{0}次",
	"搜索了{0}次…": "搜索了{0}次…",
	"搜索任务、插件或文件": "搜索任务、插件或文件",
	搜索供应商: "搜索供应商",
	搜索内容: "搜索内容",
	"搜索名称、分类或说明": "搜索名称、分类或说明",
	"搜索名称、路径或来源…": "搜索名称、路径或来源…",
	搜索工作区索引: "搜索工作区索引",
	搜索工具: "搜索工具",
	搜索成果库: "搜索成果库",
	"搜索插件未启用。到「插件」页启用 websearch 后可用。": "搜索插件未启用。到「插件」页启用 websearch 后可用。",
	搜索服务响应正常: "搜索服务响应正常",
	搜索模型: "搜索模型",
	搜索模型组: "搜索模型组",
	搜索模式: "搜索模式",
	搜索结果: "搜索结果",
	搜索节点: "搜索节点",
	搜索范围: "搜索范围",
	搜索记忆: "搜索记忆",
	搜索资料库: "搜索库",
	搜索项目: "搜索项目",
	搜索项目和会话: "搜索项目和会话",
	撤回: "撤回",
	撤销: "撤销",
	撤销后设备立即失去访问权限: "撤销后设备立即失去访问权限",
	"撤销（Ctrl/Cmd+Z）": "撤销（Ctrl/Cmd+Z）",
	操作: "操作",
	操作失败: "操作失败",
	"操作失败：{0}": "操作失败：{0}",
	支持推理: "支持推理",
	"支持注释（JSONC），保存后即时生效。": "支持注释（JSONC），保存后即时生效。",
	"收到了 {0} 的消息": "收到了 {0} 的消息",
	收藏: "收藏",
	"收藏：{0}": "收藏：{0}",
	收起: "收起",
	"收起 ": "收起 ",
	"收起 {0}": "收起 {0}",
	收起会话: "收起会话",
	收起计划: "收起计划",
	收起运行详情: "收起运行详情",
	放大对话: "放大对话",
	放弃: "放弃",
	放弃修改: "放弃修改",
	"放弃未保存的修改？": "放弃未保存的修改？",
	放弃本地修改并采用远端版本: "放弃本地修改并采用远端版本",
	"敏感路径（如 .env、SSH 凭据）写入和编辑仍会阻断。": "敏感路径（如 .env、SSH 凭据）写入和编辑仍会阻断。",
	教学示意图: "教学示意图",
	教学配图: "教学配图",
	数据: "数据",
	整理: "整理",
	记忆位置: "记忆位置",
	按项目浏览方案: "按项目浏览方案",
	方案操作: "方案操作",
	资料库分类: "资料库分类",
	知识: "知识",
	项目资料: "项目资料",
	文件: "文件",
	"文件 {0}": "文件 {0}",
	"文件 · ": "文件 · ",
	文件名: "文件名",
	"文件名（如 TEAM_RULES.md）": "文件名（如 TEAM_RULES.md）",
	文件夹: "文件夹",
	文件夹名: "文件夹名",
	文件夹名称: "文件夹名称",
	文件改动: "文件改动",
	"文件结束 · ": "文件结束 · ",
	文件缺失: "文件缺失",
	文件边界: "文件边界",
	文本: "文本",
	文本操作: "文本操作",
	文本记录: "文本记录",
	文本颜色: "文本颜色",
	"文本（不支持图片）": "文本（不支持图片）",
	文档: "文档",
	文档大纲: "文档大纲",
	文档知识: "文档知识",
	斜体: "斜体",
	新任务: "新任务",
	新会话将从这里开始: "新会话将从这里开始",
	新会话默认: "新会话默认",
	"新供应商需要填写名称和 API Key": "新供应商需要填写名称和 API Key",
	新增: "新增",
	"新增 Hook": "新增 Hook",
	"新增 {0} 行": "新增 {0} 行",
	"新增一个模式后，就可以设置它能使用的工具。": "新增一个模式后，就可以设置它能使用的工具。",
	新增供应商: "新增供应商",
	新增模型: "新增模型",
	新增模式: "新增模式",
	新增第一条角色分配: "新增第一条角色分配",
	新增触发器: "新增触发器",
	新建: "新建",
	新建任务: "新建任务",
	新建会话: "新建会话",
	新建定时任务: "新建定时任务",
	新建工作流: "新建工作流",
	新建技能: "新建技能",
	新建文件夹: "新建文件夹",
	"新建文件夹…": "新建文件夹…",
	新建方案: "新建方案",
	新建模型组: "新建模型组",
	新建节点: "新建节点",
	新建记忆: "新建记忆",
	新建项目: "新建项目",
	方案: "方案",
	方案传输: "方案传输",
	方案名称: "方案名称",
	"方案就绪后才能开工 — 在聊天里对助手说\"可以开工了\"，它会更新方案状态": "方案就绪后才能开工 — 在聊天里对助手说\"可以开工了\"，它会更新方案状态",
	方案编辑: "方案编辑",
	方案阅读: "方案阅读",
	无依赖: "无依赖",
	无多模态模型: "无多模态模型",
	无工具: "无工具",
	无序列表: "无序列表",
	无技能: "无技能",
	"无法创建模型组 {0}": "无法创建模型组 {0}",
	"无法打开学习会话，请重试": "无法打开学习会话，请重试",
	"无法打开：{0}": "无法打开：{0}",
	无法显示: "无法显示",
	"无法更新连线：端口类型不兼容或端口不存在": "无法更新连线：端口类型不兼容或端口不存在",
	"无法读取文本：{0}": "无法读取文本：{0}",
	"无法连接服务器：{0}": "无法连接服务器：{0}",
	"无法连接：端口类型不兼容或端口不存在": "无法连接：端口类型不兼容或端口不存在",
	无钩子: "无钩子",
	无需压缩: "无需压缩",
	日: "日",
	日出渐变: "日出渐变",
	日历: "日历",
	日历触发器需要时间: "日历触发器需要时间",
	日历频率: "日历频率",
	日志: "日志",
	日期: "日期",
	时区: "时区",
	时间: "时间",
	"时间 {0}": "时间 {0}",
	映射: "映射",
	"显式替换现有激活，并固定到当前 revision": "显式替换现有激活，并固定到当前 revision",
	显示名称: "显示名称",
	显示已移除: "显示已移除",
	显示更早的过程: "显示更早的过程",
	显示模块: "显示模块",
	晨会摘要: "晨会摘要",
	晨宵: "晨宵",
	智能: "智能",
	智能体: "智能体",
	"智能体目标…": "智能体目标…",
	"暂不可用：{0}": "暂不可用：{0}",
	暂停: "暂停",
	"暂停工作流，等待人工批准或拒绝。": "暂停工作流，等待人工批准或拒绝。",
	暂无: "暂无",
	暂无上下文: "暂无上下文",
	暂无上下文统计: "暂无上下文统计",
	暂无会话: "暂无会话",
	"暂无内容，创建一个开始。": "暂无内容，创建一个开始。",
	"暂无可显示的 Sub Agent 事件。": "暂无可显示的 Sub Agent 事件。",
	暂无可添加的模型: "暂无可添加的模型",
	暂无可用工具: "暂无可用工具",
	暂无可用数据: "暂无可用数据",
	暂无可用模型: "暂无可用模型",
	"暂无可用模型，可手动输入模型 ID": "暂无可用模型，可手动输入模型 ID",
	暂无已登记项目: "暂无已登记项目",
	"暂无已登记项目。": "暂无已登记项目。",
	"暂无已移除的成果。": "暂无已移除的成果。",
	暂无待处理任务: "暂无待处理任务",
	"暂无消息，发送一个任务。": "暂无消息，发送一个任务。",
	"暂无笔记关系。": "暂无笔记关系。",
	"暂无符合筛选条件的成果。": "暂无符合筛选条件的成果。",
	暂无节点: "暂无节点",
	"暂无触发器。新增后可配置手动或定时入口。": "暂无触发器。新增后可配置手动或定时入口。",
	"暂无资源统计。": "暂无资源统计。",
	"暴露为 Agent 工具": "暴露为 Agent 工具",
	更新: "更新",
	"更新 v{0} 已下载并校验，点击安装": "更新 v{0} 已下载并校验，点击安装",
	更新于: "更新于",
	更新任务清单: "更新任务清单",
	更新定时任务失败: "更新定时任务失败",
	"更新模型标识、能力和运行参数。": "更新模型标识、能力和运行参数。",
	更新计划: "更新计划",
	"更新连接信息，已有密钥不会被覆盖。": "更新连接信息，已有密钥不会被覆盖。",
	替换并激活: "替换并激活",
	最低思考强度: "最低思考强度",
	"最低思考强度 {0}": "最低思考强度 {0}",
	最后一个: "最后一个",
	最多运行次数: "最多运行次数",
	最大化: "最大化",
	最大并发: "最大并发",
	最大输出: "最大输出",
	最大运行次数: "最大运行次数",
	"最大运行次数（可选）": "最大运行次数（可选）",
	最大迭代: "最大迭代",
	最小化: "最小化",
	"最小间隔（秒）": "最小间隔（秒）",
	最新版本: "最新版本",
	最近: "最近",
	"最近一次 {0}": "最近一次 {0}",
	最近任务: "最近任务",
	最近打开: "最近打开",
	最近项目: "最近项目",
	最高思考强度: "最高思考强度",
	"最高思考强度 {0}": "最高思考强度 {0}",
	有序列表: "有序列表",
	有效期至: "有效期至",
	有新版本可用: "有新版本可用",
	有未保存修改: "有未保存修改",
	有未保存的修改: "有未保存的修改",
	服务器: "服务器",
	"服务器地址必须使用 HTTP 或 HTTPS": "服务器地址必须使用 HTTP 或 HTTPS",
	服务器地址格式无效: "服务器地址格式无效",
	"服务器未返回有效的桌面 Node": "服务器未返回有效的桌面 Node",
	"服务器请求失败（{0}）": "服务器请求失败（{0}）",
	服务器账号: "服务器账号",
	服务器返回了无效的登录凭据: "服务器返回了无效的登录凭据",
	服务地址: "服务地址",
	未上报: "未上报",
	未上报缓存: "未上报缓存",
	未保存: "未保存",
	未关联供应商: "未关联供应商",
	未分组: "未分组",
	"未发现任何 Hook。点击「新增 Hook」创建事件钩子，或切换到「原始配置」手写 JSON。": "未发现任何 Hook。点击「新增 Hook」创建事件钩子，或切换到「原始配置」手写 JSON。",
	"未发现任何 Skill。点击「新建技能」创建，或将 SKILL.md 放入技能目录（桌面端为": "未发现任何 Skill。点击「新建技能」创建，或将 SKILL.md 放入技能目录（桌面端为",
	未发现新目录: "未发现新目录",
	未启用: "未启用",
	未命中: "未命中",
	未命名定时任务: "未命名定时任务",
	未命名工作流: "未命名工作流",
	未命名来源: "未命名来源",
	未命名节点: "未命名节点",
	未命名运行: "未命名运行",
	未命名项目: "未命名项目",
	"未安装 RAG 插件；可尝试兼容搜索": "未安装 RAG 插件；可尝试兼容搜索",
	未找到匹配的项目或会话: "未找到匹配的项目或会话",
	"未找到对应笔记，无法导航。": "未找到对应笔记，无法导航。",
	"未找到该消息（可能已被删除或属于子会话）": "未找到该消息（可能已被删除或属于子会话）",
	"未找到：{0}": "未找到：{0}",
	未指定: "未指定",
	未提供命令: "未提供命令",
	"未提取到正文摘要。": "未提取到正文摘要。",
	未检查: "未检查",
	未激活: "未激活",
	未登录: "未登录",
	未知: "未知",
	未知命令: "未知命令",
	未知触发方式: "未知触发方式",
	未获取: "未获取",
	"未获得收益 · ": "未获得收益 · ",
	"未记录任务内容。": "未记录任务内容。",
	未设置事件: "未设置事件",
	未设置时间: "未设置时间",
	"未设置（可在设置中调整）": "未设置（可在设置中调整）",
	未运行: "未运行",
	未连接到搜索服务: "未连接到搜索服务",
	未选择: "未选择",
	未配置: "未配置",
	"未配置（使用内置兜底：{0}）": "未配置（使用内置兜底：{0}）",
	"未回答的子代理提问 {count} 个": "未回答的子代理提问 {count} 个",
	未完成的步骤: "未完成的步骤",
	"本地 zip 路径": "本地 zip 路径",
	本地目录: "本地目录",
	本机: "本机",
	"本机命令工具使用的 shell": "本机命令工具使用的 shell",
	本机身份: "本机身份",
	本轮产出: "本轮产出",
	"机器内存不足导致本轮中断时，Sunday 会说明原因，并写明「可用内存大于多少就自动继续」； 内存回来后在同一会话自动开新一轮接着做，最多连续 3 次。你自己先发了新消息时不再自动继续。": "机器内存不足导致本轮中断时，Sunday 会说明原因，并写明「可用内存大于多少就自动继续」； 内存回来后在同一会话自动开新一轮接着做，最多连续 3 次。你自己先发了新消息时不再自动继续。",
	权限: "权限",
	"权限偏好保存失败：{0}": "权限偏好保存失败：{0}",
	权限审批: "权限审批",
	"权限审批与输入框保持一致；工具清单由“工具模式”管理。": "权限审批与输入框保持一致；工具清单由“工具模式”管理。",
	权限审批选项: "权限审批选项",
	"权限模式保存失败，已回滚：{0}": "权限模式保存失败，已回滚：{0}",
	条件: "条件",
	条关系: "条关系",
	条用户指令: "条用户指令",
	来源: "来源",
	来自子代理: "来自子代理",
	松开以安装: "松开以安装",
	松开鼠标上传附件: "松开鼠标上传附件",
	极光渐变: "极光渐变",
	极高: "极高",
	构建稳定的工作流程: "构建稳定的工作流程",
	查看: "查看",
	"查看 git 差异": "查看 git 差异",
	"查看 git 状态": "查看 git 状态",
	查看全文: "查看全文",
	"查看其余 ": "查看其余 ",
	"查看其余 {0} 步": "查看其余 {0} 步",
	查看发布说明: "查看发布说明",
	查看官方文档: "查看官方文档",
	标准: "标准",
	标准输出: "标准输出",
	标记: "标记",
	标题: "标题",
	"标题（name）": "标题（name）",
	框架: "框架",
	"框架.{0}": "框架.{0}",
	桌面端专用: "桌面端专用",
	"档位 全局档": "档位 全局档",
	"档位 项目档": "档位 项目档",
	"检查中…": "检查中…",
	"检查失败：": "检查失败：",
	检查更新: "检查更新",
	"检查最近 24 小时的代码与数据变更，识别运行错误、数据丢失与权限越界等风险，并附代码位置与修复建议。": "检查最近 24 小时的代码与数据变更，识别运行错误、数据丢失与权限越界等风险，并附代码位置与修复建议。",
	检查连接: "检查连接",
	"检测到版本冲突，但无法读取远端版本：{0}": "检测到版本冲突，但无法读取远端版本：{0}",
	"检测到版本冲突，远端版本暂不可读取": "检测到版本冲突，远端版本暂不可读取",
	森林渐变: "森林渐变",
	棱镜渐变: "棱镜渐变",
	模型: "模型",
	"模型 ID": "模型 ID",
	"模型、MCP、命令工具、网页抓取与搜索、插件安装、软件更新下载的出口流量都将经此代理； 应用界面内的网页（渲染层）跟随系统代理设置。留空时这些流量直连，不读取系统环境变量。 本机地址（localhost、127.0.0.1、::1）始终直连。": "模型、MCP、命令工具、网页抓取与搜索、插件安装、软件更新下载的出口流量都将经此代理； 应用界面内的网页（渲染层）跟随系统代理设置。留空时这些流量直连，不读取系统环境变量。 本机地址（localhost、127.0.0.1、::1）始终直连。",
	模型与供应商: "模型",
	"模型与供应商、外观主题、工具权限等应用配置。": "模型、外观主题、工具权限等应用配置。",
	模型与思考参数: "模型与思考参数",
	"模型与思考强度：{0} {1}": "模型与思考强度：{0} {1}",
	模型分类方式: "模型分类方式",
	"模型分类方式保存失败，已回滚：{0}": "模型分类方式保存失败，已回滚：{0}",
	"模型列表加载失败，可手动输入": "模型列表加载失败，可手动输入",
	"模型可同时存在于多个组；删除组不会删除模型。": "模型可同时存在于多个组；删除组不会删除模型。",
	模型已创建并加入分组: "模型已创建并加入分组",
	模型已删除: "模型已删除",
	模型已更新: "模型已更新",
	模型已添加: "模型已添加",
	"模型指令…": "模型指令…",
	模型数量: "模型数量",
	模型组: "模型组",
	模型组列表: "模型组列表",
	模型组已创建: "模型组已创建",
	模型组已删除: "模型组已删除",
	模型组已更新: "模型组已更新",
	模型组成员: "模型组成员",
	模型组成员已更新: "模型组成员已更新",
	模型组空状态: "模型组空状态",
	模型组详情: "模型组详情",
	模型能力: "模型能力",
	模型选项: "模型选项",
	模型配置: "模型配置",
	模式: "模式",
	模式名: "模式名",
	"模式名不能为空，已取消保存": "模式名不能为空，已取消保存",
	"模式名重复：{0}，已取消保存": "模式名重复：{0}，已取消保存",
	模式说明: "模式说明",
	模板: "模板",
	模板入口: "模板入口",
	横向分布: "横向分布",
	横向滚动表格: "横向滚动表格",
	橙色: "橙色",
	次: "次",
	次数: "次数",
	"次调用 ·": "次调用 ·",
	"欢迎使用 Sunday": "欢迎使用 Sunday",
	正在: "正在",
	"正在下载 v{0}…": "正在下载 v{0}…",
	"正在下载…": "正在下载…",
	正在下载更新: "正在下载更新",
	"正在保存…": "正在保存…",
	"正在保存项目更改…": "正在保存项目更改…",
	"正在停止…": "正在停止…",
	"正在准备完整归档，请稍候…": "正在准备完整归档，请稍候…",
	"正在创建…": "正在创建…",
	正在刷新进程列表: "正在刷新进程列表",
	"正在加载…": "正在加载…",
	正在加载历史消息: "正在加载历史消息",
	"正在加载工具模式…": "正在加载工具模式…",
	"正在加载成果库…": "正在加载成果库…",
	正在加载更早消息: "正在加载更早消息",
	"正在加载笔记…": "正在加载笔记…",
	正在压缩上下文: "正在压缩上下文",
	正在同步: "正在同步",
	"正在回答…": "正在回答…",
	正在处理: "正在处理",
	"正在安装…": "正在安装…",
	正在安装更新: "正在安装更新",
	"正在打开…": "正在打开…",
	"正在检查…": "正在检查…",
	"正在生成配对码…": "正在生成配对码…",
	"正在读取 Sub Agent 记录...": "正在读取 Sub Agent 记录...",
	"正在读取…": "正在读取…",
	"正在读取后台进程…": "正在读取后台进程…",
	"正在读取定时任务…": "正在读取定时任务…",
	"正在读取文本…": "正在读取文本…",
	"正在读取记忆…": "正在读取记忆…",
	"正在读取资料库…": "正在读取库…",
	"正在读取项目…": "正在读取项目…",
	正在输出: "正在输出",
	正常: "正常",
	正文: "正文",
	"正在运行或已暂停的子代理 {count} 个": "正在运行或已暂停的子代理 {count} 个",
	此容器: "此容器",
	"此操作不可撤销，将": "此操作不可撤销，将",
	"此文件将交给系统默认应用处理。": "此文件将交给系统默认应用处理。",
	此模块暂不可用: "此模块暂不可用",
	此模块未启用: "此模块未启用",
	此电脑: "此电脑",
	此节点: "此节点",
	此节点暂不支持可视化配置: "此节点暂不支持可视化配置",
	步: "步",
	步骤: "步骤",
	"步：": "步：",
	每: "每",
	"每 {0} 秒": "每 {0} 秒",
	每天: "每天",
	"每天 {0}": "每天 {0}",
	每月: "每月",
	"每月 {0} 日 {1}": "每月 {0} 日 {1}",
	"每月日期必须是 1 到 31": "每月日期必须是 1 到 31",
	每月第几天: "每月第几天",
	每次新建: "每次新建",
	已创建任务的项目与固定会话不可更换: "已创建任务的项目与固定会话不可更换",
	"原固定会话未确认，可保留绑定或改为每次新建": "原固定会话未确认，可保留绑定或改为每次新建",
	"处理失败，可移除后重新添加": "处理失败，可移除后重新添加",
	每行一个: "每行一个",
	"每隔（秒）": "每隔（秒）",
	水平居中: "水平居中",
	"汇总昨天以来的会话进展、完成事项与待跟进项，生成不超过 6 条的口述摘要。只读分析，不改动文件。": "汇总昨天以来的会话进展、完成事项与待跟进项，生成不超过 6 条的口述摘要。只读分析，不改动文件。",
	汇聚: "汇聚",
	"汇聚具名输入并收集为对象。": "汇聚具名输入并收集为对象。",
	"没有匹配「{0}」的结果 — 换个关键词，或切到「全部」看看其他范围": "没有匹配「{0}」的结果 — 换个关键词，或切到「全部」看看其他范围",
	没有匹配的供应商: "没有匹配的供应商",
	没有匹配的文件: "没有匹配的文件",
	没有匹配的模型: "没有匹配的模型",
	没有匹配的模型组: "没有匹配的模型组",
	没有匹配的模式: "没有匹配的模式",
	没有匹配的节点: "没有匹配的节点",
	没有匹配的项目: "没有匹配的项目",
	没有匹配结果: "没有匹配结果",
	没有可切换的插件模式: "没有可切换的插件模式",
	没有找到匹配的工具: "没有找到匹配的工具",
	没有正在登记的后台进程: "没有正在登记的后台进程",
	没有长期后台进程: "没有长期后台进程",
	"注入优先级（越小越靠前）": "注入优先级（越小越靠前）",
	注入到上下文的提示文本: "注入到上下文的提示文本",
	注册: "注册",
	注释: "注释",
	"注释.{0}": "注释.{0}",
	浅色: "浅色",
	浅色从: "浅色从",
	"浅色使用象牙白承载石墨标记，暗色反转为石墨底与象牙标记。": "浅色使用象牙白承载石墨标记，暗色反转为石墨底与象牙标记。",
	"浅色使用雾蓝到奶油白，暗色使用墨绿到蓝黑背景，其他界面层保持中性。": "浅色使用雾蓝到奶油白，暗色使用墨绿到蓝黑背景，其他界面层保持中性。",
	浅色开始时间: "浅色开始时间",
	测试: "测试",
	测试失败: "测试失败",
	测试超时: "测试超时",
	测试通过: "测试通过",
	浏览: "浏览",
	"浏览…": "浏览…",
	"浏览了{0}个目录": "浏览了{0}个目录",
	"浏览了{0}个目录…": "浏览了{0}个目录…",
	浮梦: "浮梦",
	海洋渐变: "海洋渐变",
	消息附件: "消息附件",
	淡灰: "淡灰",
	深色: "深色",
	深色从: "深色从",
	深色开始时间: "深色开始时间",
	添加: "添加",
	"添加一个 OpenAI Compatible 或其他模型供应商": "添加一个 OpenAI Compatible 或其他模型供应商",
	添加一条简短说明: "添加一条简短说明",
	添加供应商: "添加供应商",
	添加到: "添加到",
	添加到当前会话: "添加到当前会话",
	添加到收藏: "添加到收藏",
	添加到文件夹: "添加到文件夹",
	添加已有模型: "添加已有模型",
	添加模型: "添加模型",
	"添加现有模型，或创建一个新模型": "添加现有模型，或创建一个新模型",
	"添加节点…": "添加节点…",
	"添加节点：{0}": "添加节点：{0}",
	添加计划: "添加计划",
	添加附件: "添加附件",
	清单: "清单",
	清理历史: "清理历史",
	"清理失败：{0}": "清理失败：{0}",
	清空全部: "清空全部",
	清除: "清除",
	"清除“全部工具”后，可以单独选择需要开放的工具。": "清除“全部工具”后，可以单独选择需要开放的工具。",
	清除搜索: "清除搜索",
	清除节点目录搜索: "清除节点目录搜索",
	渐变角度: "渐变角度",
	温度: "温度",
	激活: "激活",
	"激活会固定当前工作流 revision": "激活会固定当前工作流 revision",
	"激活失败：{0}": "激活失败：{0}",
	"激活状态刷新失败：{0}": "激活状态刷新失败：{0}",
	"灰线：未上报缓存": "灰线：未上报缓存",
	灰色区压缩: "灰色区压缩",
	灵感构思: "灵感构思",
	"点击“生成配对码”开始配对。": "点击“生成配对码”开始配对。",
	"点击选项直接提交；也可以写下你的处理方式，回车或点「发送」。": "点击选项直接提交；也可以写下你的处理方式，回车或点「发送」。",
	"点此申请 API key": "点此申请 API key",
	"然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。": "然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。",
	"然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工；方案文件的更新写回它原来的位置。": "然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工；方案文件的更新写回它原来的位置。",
	版本不符: "版本不符",
	版本信息: "版本信息",
	"版本；切换后立即生效。": "版本；切换后立即生效。",
	状态: "状态",
	"状态消息 (可选)": "状态消息 (可选)",
	"状态：{0}": "状态：{0}",
	生图: "生图",
	"生成 {0}": "生成 {0}",
	生成中: "生成中",
	生成图片: "生成图片",
	生成工具输入: "生成工具输入",
	生成配对码: "生成配对码",
	"用 LamTools 手机端查看会话、继续任务并处理审批。Core 仍只监听本机地址。": "用 LamTools 手机端查看会话、继续任务并处理审批。Core 仍只监听本机地址。",
	用一句话说明要怎么处理: "用一句话说明要怎么处理",
	"用于侧边栏中的项目辨识。": "用于侧边栏中的项目辨识。",
	用户: "用户",
	用户上传: "用户上传",
	用户名: "用户名",
	用户指令导航: "用户指令导航",
	用户消息: "用户消息",
	电脑: "电脑",
	画布元素: "画布元素",
	画布元素操作: "画布元素操作",
	画布布局工具: "画布布局工具",
	界面: "界面",
	界面密度: "界面密度",
	界面语言: "界面语言",
	留空不限: "留空不限",
	留空以保留现有密钥: "留空以保留现有密钥",
	留空时使用目录名称: "留空时使用目录名称",
	"留空时直连；填写后使用 http://127.0.0.1:端口。": "留空时直连；填写后使用 http://127.0.0.1:端口。",
	登录: "登录",
	"登录 / 账号": "登录 / 账号",
	"登录后在手机上配对，这里会列出已配对的设备。": "登录后在手机上配对，这里会列出已配对的设备。",
	"登录状态与已配对的设备。": "登录状态与已配对的设备。",
	的: "的",
	"的模型。": "的模型。",
	"目录 ": "目录 ",
	"目录名 + frontmatter name": "目录名 + frontmatter name",
	"目录路径（工作区相对或绝对）": "目录路径（工作区相对或绝对）",
	目标: "目标",
	目标与待发送输入: "目标与待发送输入",
	相关设置: "相关设置",
	相册: "相册",
	相机: "相机",
	知识关系: "知识关系",
	知识图谱: "知识图谱",
	知识层级: "知识层级",
	知道了: "知道了",
	"确定删除“{0}”及其内部 {1} 个元素？此操作不可撤销。": "确定删除“{0}”及其内部 {1} 个元素？此操作不可撤销。",
	确认: "确认",
	确认删除: "确认删除",
	确认放弃修改: "确认放弃修改",
	确认清理: "确认清理",
	确认清理队列: "确认清理队列",
	确认移除: "确认移除",
	"确认（{0}秒）": "确认（{0}秒）",
	禁止: "禁止",
	"禁用技能 {0}": "禁用技能 {0}",
	"禁用插件 {0}": "禁用插件 {0}",
	离线: "离线",
	秒: "秒",
	移出组: "移出组",
	移动: "移动",
	移动端专用: "移动端专用",
	移动端快捷操作: "移动端快捷操作",
	移动设备: "移动设备",
	移除: "移除",
	"移除 {0}": "移除 {0}",
	移除计划: "移除计划",
	移除记录: "移除记录",
	"移除进程 ": "移除进程 ",
	"空值表示无条件；表达式不满足时，下游会跳过。": "空值表示无条件；表达式不满足时，下游会跳过。",
	空闲: "空闲",
	"窗口（秒）": "窗口（秒）",
	立即安装: "立即安装",
	端口: "端口",
	笔记: "笔记",
	笔记关系图: "笔记关系图",
	笔记关联: "笔记关联",
	笔记助手: "笔记助手",
	笔记库: "笔记库",
	笔记总体关系图: "笔记总体关系图",
	笔记文件树: "笔记文件树",
	笔记来源: "笔记来源",
	笔记节点: "笔记节点",
	第: "第",
	"第 {0} / {1} 项": "第 {0} / {1} 项",
	"第 {0} 条用户指令，共 {1} 条": "第 {0} 条用户指令，共 {1} 条",
	"第 {0} 条角色分配必须选择建议模型。": "第 {0} 条角色分配必须选择建议模型。",
	"第 {0} 条角色分配的任务类型不能为空。": "第 {0} 条角色分配的任务类型不能为空。",
	"第 {0} 条角色分配的最低思考强度不能高于最高思考强度。": "第 {0} 条角色分配的最低思考强度不能高于最高思考强度。",
	"第 {0} 行": "第 {0} 行",
	"第 {0}/{1} 段": "第 {0}/{1} 段",
	等待: "等待",
	等待中: "等待中",
	等待事件: "等待事件",
	等待你的选择: "等待你的选择",
	"等待外部事件后继续执行。": "等待外部事件后继续执行。",
	等待选择: "等待选择",
	等待回答: "等待回答",
	策略: "策略",
	"策略作用于工作流运行；被限制的运行会进入可重试暂停态，不占用执行槽。": "策略作用于工作流运行；被限制的运行会进入可重试暂停态，不占用执行槽。",
	筛选资料: "筛选资料",
	筛选资料库: "筛选库",
	"管理 web_search 工具使用的搜索引擎内核与网络代理，保存到 websearch 插件配置后即时生效。": "管理 web_search 工具使用的搜索引擎内核与网络代理，保存到 websearch 插件配置后即时生效。",
	"管理事件钩子。未信任的 Hook 不会执行，需在此审核后启用。": "管理事件钩子。未信任的 Hook 不会执行，需在此审核后启用。",
	管理你的知识: "管理你的知识",
	管理定时任务: "管理定时任务",
	"管理已发现的 Skills，禁用后不会出现在斜杠命令中；新建技能写入用户级技能目录，Agent 按需 load_skill 调取。": "管理已发现的 Skills，禁用后不会出现在斜杠命令中；新建技能写入用户级技能目录，Agent 按需 load_skill 调取。",
	"管理已安装的插件，开关它们带来的界面与工具。": "管理已安装的插件，开关它们带来的界面与工具。",
	"管理模型接入、供应商配置与默认模型选择。": "管理模型接入、供应商配置与默认模型选择。",
	管理目标: "管理目标",
	类型: "类型",
	"类型 {0}": "类型 {0}",
	粉色: "粉色",
	粘贴: "粘贴",
	"粘贴失败：当前环境无法读取剪贴板": "粘贴失败：当前环境无法读取剪贴板",
	系统: "系统",
	系统打开: "系统打开",
	"系统提示词…": "系统提示词…",
	索引可用: "索引可用",
	索引异常: "索引异常",
	索引未检查: "索引未检查",
	紧凑: "紧凑",
	紫色: "紫色",
	紫蓝渐变: "紫蓝渐变",
	红色: "红色",
	纯文本: "纯文本",
	"纯色层级更安静，并以清晰实线边界维持长期工作的可读性。": "纯色层级更安静，并以清晰实线边界维持长期工作的可读性。",
	纵向分布: "纵向分布",
	终止进程: "终止进程",
	"终止进程 ": "终止进程 ",
	"终止这个回合？": "终止这个回合？",
	结束: "结束",
	结果: "结果",
	"结果上限 limit（默认 5，1-20）": "结果上限 limit（默认 5，1-20）",
	结论: "结论",
	"给 Sunday 发消息...": "给 Sunday 发消息...",
	"给 Sunday 发送任务...": "给 Sunday 发送任务...",
	"继承全局策略：{0}": "继承全局策略：{0}",
	"继承全局（当前：{0}）": "继承全局（当前：{0}）",
	继续编辑: "继续编辑",
	"继续问…": "继续问…",
	绿色: "绿色",
	缓存: "缓存",
	缓存命中率: "缓存命中率",
	"缓存（": "缓存（",
	编排: "编排",
	编辑: "编辑",
	"编辑 {0}": "编辑 {0}",
	编辑供应商: "编辑供应商",
	编辑右侧面板布局: "编辑右侧面板布局",
	编辑定时任务: "编辑定时任务",
	编辑工作流: "编辑工作流",
	编辑待发送内容: "编辑待发送内容",
	编辑文件: "编辑文件",
	编辑条件: "编辑条件",
	编辑模型: "编辑模型",
	编辑消息: "编辑消息",
	编辑笔记全文: "编辑笔记全文",
	编辑节点: "编辑节点",
	编辑连线条件: "编辑连线条件",
	缺少可打开的附件标识: "缺少可打开的附件标识",
	缺少可读取的文本路径: "缺少可读取的文本路径",
	网关: "网关",
	网关运行中: "网关运行中",
	网格吸附已关闭: "网格吸附已关闭",
	网格吸附已开启: "网格吸附已开启",
	网格视图: "网格视图",
	置顶: "置顶",
	置顶会话: "置顶会话",
	置顶项目: "置顶项目",
	翻译: "翻译",
	耗时: "耗时",
	"耗时 ": "耗时 ",
	"耗时 {0} s": "耗时 {0} s",
	"耗时 —": "耗时 —",
	聊天: "聊天",
	聚焦选中: "聚焦选中",
	"背景板 / 侧边栏": "背景板 / 侧边栏",
	能力: "能力",
	能力分类: "能力分类",
	"能力的模型。保存到": "能力的模型。保存到",
	自动: "自动",
	自动检查: "自动检查",
	"自动模式按 WSL → Git Bash → PowerShell 的顺序选择可用 shell；手动选择的 shell 不可用时也会按此顺序回退。": "自动模式按 WSL → Git Bash → PowerShell 的顺序选择可用 shell；手动选择的 shell 不可用时也会按此顺序回退。",
	"自动继续的内存阈值（GB）": "自动继续的内存阈值（GB）",
	"自动继续的内存阈值（GB）：可用内存 = 物理内存 + 页面文件还能分配的量。调高更保守，但要等更久。": "自动继续的内存阈值（GB）：可用内存 = 物理内存 + 页面文件还能分配的量。调高更保守，但要等更久。",
	"自动（内置声明）": "自动（内置声明）",
	自定义: "自定义",
	"自定义工作流节点。": "自定义工作流节点。",
	自定义接口: "自定义接口",
	自定义证书: "自定义证书",
	自检: "自检",
	"自迭代 (loop)": "自迭代 (loop)",
	节流: "节流",
	"节流 {0}s": "节流 {0}s",
	节点: "节点",
	"节点 {0} · 画布元素 {1}": "节点 {0} · 画布元素 {1}",
	节点分类: "节点分类",
	节点参数: "节点参数",
	节点已对齐: "节点已对齐",
	节点已横向分布: "节点已横向分布",
	节点已纵向分布: "节点已纵向分布",
	节点标题: "节点标题",
	节点目录: "节点目录",
	节点目录筛选: "节点目录筛选",
	"英 {0} 美 {1}": "英 {0} 美 {1}",
	"范围 {0}-{1} 行": "范围 {0}-{1} 行",
	"范围进度，尚未独立评估": "范围进度，尚未独立评估",
	草稿: "草稿",
	莓果渐变: "莓果渐变",
	"莓紫、灰蓝与青绿的横向渐变。": "莓紫、灰蓝与青绿的横向渐变。",
	获取网页: "获取网页",
	"获取网页 {0}": "获取网页 {0}",
	蓝色: "蓝色",
	行: "行",
	行内代码: "行内代码",
	"补齐缺少的端口（": "补齐缺少的端口（",
	表单说明: "表单说明",
	表格: "表格",
	覆盖: "覆盖",
	"规则会统一追加到 sub_agent 调用纪律之后。任务类型匹配时，为主 Agent 提供建议的子代理类型、模型与思考强度范围。": "规则会统一追加到 sub_agent 调用纪律之后。任务类型匹配时，为主 Agent 提供建议的子代理类型、模型与思考强度范围。",
	视图切换: "视图切换",
	视觉: "视觉",
	角色: "角色",
	角色分配: "角色分配",
	解释: "解释",
	解锁: "解锁",
	"解锁 {0}": "解锁 {0}",
	触发器: "触发器",
	"触发器 ID 不能为空": "触发器 ID 不能为空",
	"触发器 ID 已存在：{0}": "触发器 ID 已存在：{0}",
	"触发器 {0}": "触发器 {0}",
	触发器列表: "触发器列表",
	"触发器已保存。": "触发器已保存。",
	触发器激活: "触发器激活",
	触发器类型: "触发器类型",
	计划: "计划",
	计划更新失败: "计划更新失败",
	"计划：{0} 步": "计划：{0} 步",
	"让 agent 完成的目标…": "让 agent 完成的目标…",
	记忆: "记忆",
	记忆名称: "记忆名称",
	"记忆就是普通文件：写在这里的，助手在之后的每个会话里都能读到。": "记忆就是普通文件：写在这里的，助手在之后的每个会话里都能读到。",
	记忆档位: "记忆档位",
	记忆续跑: "记忆续跑",
	记忆编辑: "记忆编辑",
	记忆阅读: "记忆阅读",
	设为预设首选: "设为预设首选",
	设备: "设备",
	"设备 ID": "设备 ID",
	设备与工作环境: "设备与工作环境",
	设置: "设置",
	设置分区: "设置分区",
	"设置界面语言、网络连接与运行偏好。": "设置界面语言、网络连接与运行偏好。",
	设计创作: "设计创作",
	询问: "询问",
	该供应商下还没有模型: "该供应商下还没有模型",
	该目录已在列表中: "该目录已在列表中",
	该组还没有模型: "该组还没有模型",
	该连线已经存在: "该连线已经存在",
	详情: "详情",
	详细调整: "详细调整",
	"说明何时使用，供 Agent 检索": "说明何时使用，供 Agent 检索",
	"说明希望如何处理…": "说明希望如何处理…",
	"请先保存工作流并解决冲突，再激活触发器": "请先保存工作流并解决冲突，再激活触发器",
	"请先新增供应商，再添加模型": "请先新增供应商，再添加模型",
	"请先添加供应商/模型（设置 → 模型与供应商）": "请先添加供应商/模型（设置 → 模型）",
	请先选择会话: "请先选择会话",
	请先选择供应商: "请先选择供应商",
	"请填写必填输入：{0}": "请填写必填输入：{0}",
	请求中: "请求中",
	"请输入有效 JSON：{0}": "请输入有效 JSON：{0}",
	"请选择完整归档的保存位置…": "请选择完整归档的保存位置…",
	读: "读",
	"读取 {0}": "读取 {0}",
	读取中: "读取中",
	"读取中…": "读取中…",
	"读取了{0}个文件": "读取了{0}个文件",
	"读取了{0}个文件…": "读取了{0}个文件…",
	读取失败: "读取失败",
	读取定时任务失败: "读取定时任务失败",
	读取文件: "读取文件",
	读取运行记录失败: "读取运行记录失败",
	"读取运行记录…": "读取运行记录…",
	"读取运行详情失败：{0}": "读取运行详情失败：{0}",
	调度: "调度",
	调度方式: "调度方式",
	调整主界面: "调整主界面",
	"调整内容区的信息密度。": "调整内容区的信息密度。",
	调整子代理面板宽度: "调整子代理面板宽度",
	调整宽高: "调整宽高",
	调整控件: "调整控件",
	"调整此任务的执行时间、指令和运行方式。": "调整此任务的执行时间、指令和运行方式。",
	调整背景板和侧边栏: "调整背景板和侧边栏",
	调整输入栏: "调整输入栏",
	调用: "调用",
	"调用 MCP 工具": "调用 MCP 工具",
	"调用一次 (none)": "调用一次 (none)",
	"调用了{0}个工具": "调用了{0}个工具",
	"调用另一个工作流。": "调用另一个工作流。",
	"调用智能体执行任务，可按需使用工具。": "调用智能体执行任务，可按需使用工具。",
	"象牙白与石墨灰的纯色主题。": "象牙白与石墨灰的纯色主题。",
	负责人: "负责人",
	"负责逐工具能力边界，不在这里重复配置。": "负责逐工具能力边界，不在这里重复配置。",
	账号: "账号",
	账号与设备: "账号与设备",
	"账号绑定命令将在桌面 Tauri 运行时启用。": "账号绑定命令将在桌面 Tauri 运行时启用。",
	资料: "资料",
	"资料 / 记忆 / 方案 — 一个入口三块内容。": "资料 / 记忆 / 方案 — 一个入口三块内容。",
	资料库: "库",
	"资料库 › {0}": "库 › {0}",
	"资料库 › 资料": "库 › 资料",
	资料库分区: "库分区",
	资料库还是空的: "库还是空的",
	资源: "资源",
	超时: "超时",
	"超时 ": "超时 ",
	"超时 (秒)": "超时 (秒)",
	"超时秒数 timeout": "超时秒数 timeout",
	"超时（秒）": "超时（秒）",
	超高: "超高",
	跟随系统: "跟随系统",
	"跨项目共享的记忆 — 模型在会话里读它，你在这里整理它。": "跨项目共享的记忆 — 模型在会话里读它，你在这里整理它。",
	"跨项目查找会话、消息、方案与文件。": "跨项目查找会话、消息、方案与文件。",
	路径: "路径",
	跳过: "跳过",
	转到注册: "转到注册",
	转换: "转换",
	"转换（兼容）": "转换（兼容）",
	轻: "轻",
	输入: "输入",
	"输入你的回答…": "输入你的回答…",
	"输入关键词搜索任务、插件或文件": "输入关键词搜索任务、插件或文件",
	"输入内容...": "输入内容...",
	"输入内容…": "输入内容…",
	"输入必须是对象：{0}": "输入必须是对象：{0}",
	"输入必须是数字：{0}": "输入必须是数字：{0}",
	"输入必须是数组：{0}": "输入必须是数组：{0}",
	输入栏: "输入栏",
	"输入框里的“询问 / 自动 / 完全访问”是当前会话的实时状态；切换到自动或完全访问会立即放行待审批操作。": "输入框里的“询问 / 自动 / 完全访问”是当前会话的实时状态；切换到自动或完全访问会立即放行待审批操作。",
	输入端口: "输入端口",
	输入端口类型: "输入端口类型",
	输入输出: "输入输出",
	输出: "输出",
	"输出工作流结果。": "输出工作流结果。",
	"输出格式（文本说明，可选）": "输出格式（文本说明，可选）",
	输出端口: "输出端口",
	"输出端口 = JSON 字段（强制 JSON 输出）": "输出端口 = JSON 字段（强制 JSON 输出）",
	"输出端口 = JSON 键名（stdout 是 JSON 时自动拆分）": "输出端口 = JSON 键名（stdout 是 JSON 时自动拆分）",
	"输出端口 = 给同名变量赋值": "输出端口 = 给同名变量赋值",
	输出端口类型: "输出端口类型",
	"输出预设的常量值。": "输出预设的常量值。",
	过程: "过程",
	过程图标颜色: "过程图标颜色",
	过程图标颜色十六进制值: "过程图标颜色十六进制值",
	运行: "运行",
	"运行 ID": "运行 ID",
	"运行 {0}": "运行 {0}",
	"运行一条 Shell 命令。": "运行一条 Shell 命令。",
	运行与适配: "运行与适配",
	运行中: "运行中",
	"运行中…": "运行中…",
	运行事件: "运行事件",
	运行历史: "运行历史",
	运行命令: "运行命令",
	运行失败: "运行失败",
	"运行失败：{0}": "运行失败：{0}",
	运行整个工作流: "运行整个工作流",
	运行时: "运行时",
	运行模式: "运行模式",
	运行模式与权限参数: "运行模式与权限参数",
	"运行模式与权限：{0} · {1}": "运行模式与权限：{0} · {1}",
	运行模式选项: "运行模式选项",
	运行此节点: "运行此节点",
	运行状态: "运行状态",
	运行策略: "运行策略",
	运行结果: "运行结果",
	"运行节点…": "运行节点…",
	运行详情: "运行详情",
	运行输入: "运行输入",
	"运行输入必须是 JSON 对象": "运行输入必须是 JSON 对象",
	"运行输入（JSON，可选）": "运行输入（JSON，可选）",
	运行进度: "运行进度",
	运行链路: "运行链路",
	返回: "返回",
	返回主会话: "返回主会话",
	返回主界面: "返回主界面",
	返回会话: "返回会话",
	"返回会话（Esc）": "返回会话（Esc）",
	返回列表: "返回列表",
	返回学习: "返回学习",
	返回对话: "返回对话",
	返回登录: "返回登录",
	还原: "还原",
	"还没有 Markdown 笔记。": "还没有 Markdown 笔记。",
	还没有供应商: "还没有供应商",
	"还没有内容。": "还没有内容。",
	还没有定时任务: "还没有定时任务",
	还没有工作模式: "还没有工作模式",
	"还没有归档 — 在文件卡片的菜单里「归到文件夹」就会出现在这里。": "还没有归档 — 在文件卡片的菜单里「归到文件夹」就会出现在这里。",
	"还没有摘要 — 打开写第一段。": "还没有摘要 — 打开写第一段。",
	"还没有收藏的方案 — 在方案卡片的菜单里「添加到收藏」。": "还没有收藏的方案 — 在方案卡片的菜单里「添加到收藏」。",
	还没有方案: "还没有方案",
	还没有模型组: "还没有模型组",
	还没有运行历史: "还没有运行历史",
	"还没有运行记录。": "还没有运行记录。",
	还没有项目有记忆: "还没有项目有记忆",
	这一层还没有文件: "这一层还没有文件",
	这一行没有可打开的文件路径: "这一行没有可打开的文件路径",
	"这个子代理还没有产生过程记录。": "这个子代理还没有产生过程记录。",
	这个文件夹还是空的: "这个文件夹还是空的",
	"这个文件夹还是空的 — 点右上角「新建方案」，它会建在这里。": "这个文件夹还是空的 — 点右上角「新建方案」，它会建在这里。",
	"这个文件夹里还没有记忆文件。": "这个文件夹里还没有记忆文件。",
	这个模式可以使用全部工具: "这个模式可以使用全部工具",
	"这个状态下暂无任务。": "这个状态下暂无任务。",
	"这个状态下暂无方案。": "这个状态下暂无方案。",
	"这个账号还没有已登记设备。": "这个账号还没有已登记设备。",
	"这些信息用于连接模型服务。": "这些信息用于连接模型服务。",
	"这些设置只作为新会话的起点，不会静默改变已经运行的任务。": "这些设置只作为新会话的起点，不会静默改变已经运行的任务。",
	这条消息没有可用的回合: "这条消息没有可用的回合",
	"这段引用在文档中出现多次，无法安全锁定；请在编辑态框选。": "这段引用在文档中出现多次，无法安全锁定；请在编辑态框选。",
	这片记忆还是空的: "这片记忆还是空的",
	"这里还没有可显示的知识点；先在学习会话中让 AI 建立知识网。": "这里还没有可显示的知识点；先在学习会话中让 AI 建立知识网。",
	这里还没有子文件夹: "这里还没有子文件夹",
	进度: "进度",
	进程日志: "进程日志",
	进行中: "进行中",
	进阶: "进阶",
	"远程图片仅在 Study 中显示：{0}": "远程图片仅在 Study 中显示：{0}",
	"远端工作流有更新，请处理冲突": "远端工作流有更新，请处理冲突",
	"连接一个可用的模型服务。": "连接一个可用的模型服务。",
	连接信息: "连接信息",
	连接异常: "连接异常",
	连线已更新: "连线已更新",
	迭代模式: "迭代模式",
	"追加加载的文件（addition）": "追加加载的文件（addition）",
	退出条件: "退出条件",
	"退出条件（Python 表达式）": "退出条件（Python 表达式）",
	"退出码 ": "退出码 ",
	"退出码 {0}": "退出码 {0}",
	退出账号: "退出账号",
	"适合长时间处理任务与配置。": "适合长时间处理任务与配置。",
	适应画布: "适应画布",
	"选中文字后右键，即可解释、询问或翻译。": "选中文字后右键，即可解释、询问或翻译。",
	选填: "选填",
	"选填，如限速、用途、注意事项等": "选填，如限速、用途、注意事项等",
	"选填，留空时使用模型 ID": "选填，留空时使用模型 ID",
	选择: "选择",
	"选择 {0}": "选择 {0}",
	"选择一个工作目录，系统会为项目准备基础配置。": "选择一个工作目录，系统会为项目准备基础配置。",
	"选择一个已登记的项目继续工作。": "选择一个已登记的项目继续工作。",
	"选择主题随系统变化、固定在一个模式，或按时段自动切换。": "选择主题随系统变化、固定在一个模式，或按时段自动切换。",
	选择供应商: "选择供应商",
	"选择官方模板，或手动填写服务信息。": "选择官方模板，或手动填写服务信息。",
	选择工作模式: "选择工作模式",
	"选择工作流 JSON 文件": "选择工作流 JSON 文件",
	选择工作环境: "选择工作环境",
	选择已有照片: "选择已有照片",
	选择已登记项目: "选择已登记项目",
	"选择应用界面的显示语言。不会更改对话内容或模型的回答语言。": "选择应用界面的显示语言。不会更改对话内容或模型的回答语言。",
	选择或填写项目地址: "选择或填写项目地址",
	"选择或输入模型 ID": "选择或输入模型 ID",
	选择模型: "选择模型",
	选择模型组: "选择模型组",
	"选择模板后，按官方页面申请 API key；免费模型通常有额度或容量限制。": "选择模板后，按官方页面申请 API key；免费模型通常有额度或容量限制。",
	选择此目录: "选择此目录",
	选择目录: "选择目录",
	选择要放入: "选择要放入",
	选择附件来源: "选择附件来源",
	选择项目: "选择项目",
	"选择项目后查看成果库。": "选择项目后查看成果库。",
	选择项目目录: "选择项目目录",
	透明度: "透明度",
	"逐工具白名单、工具模式与扩展权限分别管理": "逐工具白名单、工具模式与扩展权限分别管理",
	通用: "通用",
	通用文件夹: "通用文件夹",
	通过对话创建笔记: "通过对话创建笔记",
	速率限制: "速率限制",
	"遍历数组 (map)": "遍历数组 (map)",
	配图: "配图",
	配对新设备: "配对新设备",
	配置: "配置",
	"配置 sub_agent 调用提示词，指导主 Agent 如何与何时委派子 Agent（model/mode 等）。": "配置 sub_agent 调用提示词，指导主 Agent 如何与何时委派子 Agent（model/mode 等）。",
	"配置任务的执行时间、指令和运行方式。": "配置任务的执行时间、指令和运行方式。",
	配置完成: "配置完成",
	配置文件: "配置文件",
	配置模型供应商: "配置模型供应商",
	采用远端版本: "采用远端版本",
	重做: "重做",
	"重做（Ctrl/Cmd+Shift+Z）": "重做（Ctrl/Cmd+Shift+Z）",
	重合区域: "重合区域",
	"重合区域：": "重合区域：",
	重命名: "重命名",
	"重命名会话 {0}": "重命名会话 {0}",
	"重命名失败：{0}": "重命名失败：{0}",
	重命名方案: "重命名方案",
	重命名模型组: "重命名模型组",
	重新下载: "重新下载",
	重新显示首次引导: "重新显示首次引导",
	重新检查: "重新检查",
	重试: "重试",
	重试中: "重试中",
	"重试中 {0}/{1}": "重试中 {0}/{1}",
	重试次数: "重试次数",
	重连中: "重连中",
	钩子: "钩子",
	钩子·已信任: "钩子·已信任",
	链接: "链接",
	锁定选中内容: "锁定选中内容",
	错误处理: "错误处理",
	错误输出: "错误输出",
	"长期驻留（轮次结束后继续运行）": "长期驻留（轮次结束后继续运行）",
	问题: "问题",
	间隔: "间隔",
	间隔秒数: "间隔秒数",
	"间隔触发器需要 every_seconds": "间隔触发器需要 every_seconds",
	"阈值需要是 0.5 到 1024 之间的数字（GB）": "阈值需要是 0.5 到 1024 之间的数字（GB）",
	"队列 ID": "队列 ID",
	队列与历史: "队列与历史",
	队列优先级: "队列优先级",
	"队列刷新失败：{0}": "队列刷新失败：{0}",
	队列视图: "队列视图",
	队列运行详情: "队列运行详情",
	防抖: "防抖",
	"防抖 {0}s": "防抖 {0}s",
	防抖模式: "防抖模式",
	附件: "附件",
	"附件上传失败：{0}": "附件上传失败：{0}",
	附件预览失败: "附件预览失败",
	附件预览已读取: "附件预览已读取",
	降级输出: "降级输出",
	降级输出端口: "降级输出端口",
	降级默认值: "降级默认值",
	"限速 {0}/{1}s": "限速 {0}/{1}s",
	随轮次结束清理: "随轮次结束清理",
	隐藏已移除: "隐藏已移除",
	"雾蓝到奶油白的浅色渐变。": "雾蓝到奶油白的浅色渐变。",
	需压缩: "需压缩",
	需确认: "需确认",
	需要你确认: "需要你确认",
	"需要你确认，共 {0} 项": "需要你确认，共 {0} 项",
	青色: "青色",
	面板: "面板",
	音视频: "音视频",
	顶对齐: "顶对齐",
	项: "项",
	项目: "项目",
	"项目作用域的 sub_agent 配置，会覆盖全局配置。留空保存可回退到继承的全局 / 内置默认。": "项目作用域的 sub_agent 配置，会覆盖全局配置。留空保存可回退到继承的全局 / 内置默认。",
	"项目作用域的元信息与 AGENTS.md 指令。": "项目作用域的元信息与 AGENTS.md 指令。",
	"项目保存工作目录、会话和运行配置。你也可以打开已使用过的目录。": "项目保存工作目录、会话和运行配置。你也可以打开已使用过的目录。",
	"项目列表不可用，无法进入项目记忆": "项目列表不可用，无法进入项目记忆",
	项目名称: "项目名称",
	项目图标: "项目图标",
	项目图标与颜色: "项目图标与颜色",
	项目地址: "项目地址",
	项目外观: "项目外观",
	"项目将保存在当前设备。": "项目将保存在当前设备。",
	"项目尚未配置覆盖；选择策略并保存后，仅写入当前项目。": "项目尚未配置覆盖；选择策略并保存后，仅写入当前项目。",
	项目成果库: "项目成果库",
	项目操作: "项目操作",
	"项目文件和自动生成的 AGENTS.md 将存放在此目录。": "项目文件和自动生成的 AGENTS.md 将存放在此目录。",
	项目目录: "项目目录",
	项目规则: "项目规则",
	项目记忆: "项目记忆",
	"项目记忆按项目归档 — 先选一个项目，再整理它的记忆。": "项目记忆按项目归档 — 先选一个项目，再整理它的记忆。",
	项目设置: "项目设置",
	项目设置分区: "项目设置分区",
	"项目里进出的文件 — 用户上传、中间产物与最终产物。": "项目里进出的文件 — 用户上传、中间产物与最终产物。",
	项目颜色: "项目颜色",
	"项；文件本身不会被删除。": "项；文件本身不会被删除。",
	预览: "预览",
	"预览 {0}": "预览 {0}",
	预览排版: "预览排版",
	预设颜色: "预设颜色",
	预设首选: "预设首选",
	频率: "频率",
	颜色: "颜色",
	"颜色节点、透明度与界面密度": "颜色节点、透明度与界面密度",
	风险扫描: "风险扫描",
	首个执行: "首个执行",
	首次任务: "首次任务",
	首次使用引导: "首次使用引导",
	验证: "验证",
	验证未通过: "验证未通过",
	高: "高",
	"高危命令默认需要运行前确认（自动批准模式除外）。": "高危命令默认需要运行前确认（自动批准模式除外）。",
	高级工具白名单: "高级工具白名单",
	高级设置: "高级设置",
	高级调整: "高级调整",
	"高级适配 JSON": "高级适配 JSON",
	"高级适配 JSON 必须是对象": "高级适配 JSON 必须是对象",
	默认: "默认",
	"默认值（空=哨兵跳过）": "默认值（空=哨兵跳过）",
	"默认内核 provider": "默认内核 provider",
	默认多模态解析模型: "默认多模态解析模型",
	"默认审批策略保存失败，已回滚：{0}": "默认审批策略保存失败，已回滚：{0}",
	默认搜索内核: "默认搜索内核",
	默认模型: "默认模型",
	"（国内可达，推荐）· bing（英文/分词正常词可用）· ddg（海外备胎）。 外部工具（GPL/AGPL 等独立进程）经 subprocess/http 接入，需手动配置 JSONC。": "（国内可达，推荐）· bing（英文/分词正常词可用）· ddg（海外备胎）。 外部工具（GPL/AGPL 等独立进程）经 subprocess/http 接入，需手动配置 JSONC。",
	"（支持": "（支持",
	"（无）": "（无）",
	"（日志为空）": "（日志为空）",
	"（暂无日志输出）": "（暂无日志输出）",
	"（检查网络后重试）": "（检查网络后重试）",
	"（空指令）": "（空指令）",
	"（统一配置目录）。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。": "（统一配置目录）。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。",
	"（还没有内容）": "（还没有内容）",
	"（还没有摘要）": "（还没有摘要）",
	"（默认 work_root）": "（默认 work_root）",
	"（默认模型）": "（默认模型）",
	"＋ 新增模型": "＋ 新增模型",
	"＋ 新建供应商": "＋ 新建供应商",
	"＋ 追加文件": "＋ 追加文件",
	"，且无法恢复。": "，且无法恢复。",
	"，但没有适用于本平台的安装包（可到发布页查看）": "，但没有适用于本平台的安装包（可到发布页查看）",
	"，全局叠加到每个工作区（工作区自己的 load_context.jsonc 在其上叠加）。CLI：": "，全局叠加到每个工作区（工作区自己的 load_context.jsonc 在其上叠加）。CLI：",
	"，移动端为应用私有技能目录）。": "，移动端为应用私有技能目录）。",
	"，里面的条目也会一起删掉": "，里面的条目也会一起删掉",
	"：暂无可配置参数": "：暂无可配置参数",
	"thinking.off": "关闭",
	"保存修改？": "保存修改？",
	丢弃修改: "丢弃修改",
	"未能保存，请检查修改后重试。": "未能保存，请检查修改后重试。",
	自动恢复阈值: "自动恢复阈值",
	子代理指南: "子代理指南",
	代理地址: "代理地址",
	直连地址: "直连地址",
	"CA 证书": "CA 证书",
	"请填写必填项并检查输入格式。": "请填写必填项并检查输入格式。",
	"配置已保存，但未能完成同步：{0}": "配置已保存，但未能完成同步：{0}",
	继续运行: "继续运行",
	重试启动: "重试启动",
	"新插件系统（预览）": "新插件系统（预览）",
	"与当前插件页互不影响。这里只验证清单、启停和卸载。": "与当前插件页互不影响。这里只验证清单、启停和卸载。",
	"还没有插件。在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。": "还没有插件。在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。",
	禁用: "禁用",
	没有声明能力: "没有声明能力",
	"声明错误：{0}": "声明错误：{0}",
	"加载错误 {0}": "加载错误 {0}",
	"卸载 {0}？data 目录会保留。": "卸载 {0}？data 目录会保留。",
	"已卸载 {0}，data 目录保留。": "已卸载 {0}，data 目录保留。",
	会修改数据: "会修改数据",
	"sha256（可选）": "sha256（可选）",
	"{0} 条匹配": "{0} 条匹配",
	"内核（不可替换）": "内核（不可替换）",
	"加载配置中…": "加载配置中…",
	压缩包: "压缩包",
	可替换模块: "可替换模块",
	"字段 {0} 需要合法的 JSON。": "字段 {0} 需要合法的 JSON。",
	"已保存 {0} 的配置。": "已保存 {0} 的配置。",
	"当前环境没有桌面窗口，插件窗口只能在桌面端打开。": "当前环境没有桌面窗口，插件窗口只能在桌面端打开。",
	"打开窗口 {0}": "打开窗口 {0}",
	收起配置: "收起配置",
	"更新（同名替换，data 保留）": "更新（同名替换，data 保留）",
	"查行为表：模块名或片段（如 prompt、plugin_system.host）": "查行为表：模块名或片段（如 prompt、plugin_system.host）",
	查询: "查询",
	没有声明依赖: "没有声明依赖",
	"清单、启停、安装、更新与卸载都在这里。": "清单、启停、安装、更新与卸载都在这里。",
	"确定执行 {0}？": "确定执行 {0}？",
	"确定执行 {0}？该操作会修改数据。": "确定执行 {0}？该操作会修改数据。",
	"自定义配置面板加载失败：{0}": "自定义配置面板加载失败：{0}",
	"这个插件没有可配置项。": "这个插件没有可配置项。",
	筛选文档: "筛选文档",
	"Wiki 目录": "Wiki 目录",
	目录: "目录",
	文档导航: "文档导航",
	没有匹配的文档: "没有匹配的文档",
	没有可用的文档: "没有可用的文档",
	"data 目录会保留": "data 目录会保留",
	"{0} / {1}": "{0} / {1}",
	"{0} 个已启用": "{0} 个已启用",
	"{0} 个插件": "{0} 个插件",
	"{0} 个需要处理": "{0} 个需要处理",
	"依赖：{0}": "依赖：{0}",
	入口: "入口",
	全局: "全局",
	"分屏打开 {0}": "分屏打开 {0}",
	"卸载 {0}": "卸载 {0}",
	"卸载插件？": "卸载插件？",
	启动失败: "启动失败",
	"启用 {0}": "启用 {0}",
	"在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。": "在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。",
	声明错误: "声明错误",
	复制安装路径: "复制安装路径",
	安全模式已跳过: "安全模式已跳过",
	安装或更新插件: "安装或更新插件",
	安装来源: "安装来源",
	安装来源地址: "安装来源地址",
	已停止: "已停止",
	"已安装 {0}": "已安装 {0}",
	"已更新 {0}": "已更新 {0}",
	"换个关键词，或清除筛选条件。": "换个关键词，或清除筛选条件。",
	"插件代码已更新，重启应用后模块覆盖和全局脚本将生效。": "插件代码已更新，重启应用后模块覆盖和全局脚本将生效。",
	插件配置: "插件配置",
	"搜索插件、能力或路径": "搜索插件、能力或路径",
	收起安装: "收起安装",
	"更新会覆盖同名插件，data 目录会保留。": "更新会覆盖同名插件，data 目录会保留。",
	未声明能力: "未声明能力",
	"本地目录、压缩包或链接，三种来源共用一条流程。": "本地目录、压缩包或链接，三种来源共用一条流程。",
	查询行为表: "查询行为表",
	"模块名或片段（如 prompt、plugin_system.host）": "模块名或片段（如 prompt、plugin_system.host）",
	正在切换: "正在切换",
	正在启动: "正在启动",
	"没有加载错误。": "没有加载错误。",
	没有匹配的插件: "没有匹配的插件",
	没有描述: "没有描述",
	清除筛选: "清除筛选",
	"禁用 {0}": "禁用 {0}",
	等待启动: "等待启动",
	筛选插件: "筛选插件",
	缺失: "缺失",
	行为表查询与加载错误: "行为表查询与加载错误",
	诊断与行为表: "诊断与行为表",
	运行就绪: "运行就绪",
	还没有插件: "还没有插件",
	需要处理: "需要处理",
	"（缺 {0}，可用 pip 安装；不阻止安装）": "（缺 {0}，可用 pip 安装；不阻止安装）",
	自定义配置面板加载失败: "自定义配置面板加载失败",
	无法加载插件: "无法加载插件",
	"检查后台连接后再试一次。": "检查后台连接后再试一次。",
	再试一次: "再试一次",
	"QQ robot": "QQ robot",
	插件页面: "插件页面",
	源代码与许可证: "源代码与许可证",
	"当前显示缓存目录；安装时会重新核对 GitHub 最新发布。": "当前显示缓存目录；安装时会重新核对 GitHub 最新发布。",
	插件市场: "插件市场",
	"从 GitHub 安装插件": "从 GitHub 安装插件",
	插件能力: "插件能力",
	"暂时无法获取市场目录，请检查网络后重试。": "暂时无法获取市场目录，请检查网络后重试。",
	"正在连接插件市场…": "正在连接插件市场…",
	版本暂不可用: "版本暂不可用",
	"独立发布，按需安装。网络拓展可用时自动优化下载，安装前校验文件。": "独立发布，按需安装。网络拓展可用时自动优化下载，安装前校验文件。",
	视频与字幕检索: "视频与字幕检索",
	内容与信息: "内容与信息",
	重新连接: "重新连接",
	每日内容简报: "每日内容简报",
	消息与协作: "消息与协作",
	刷B站: "刷B站",
	"QQ 私聊与群聊": "QQ 私聊与群聊",
	已安装: "已安装",
	"下载并校验中…": "下载并校验中…",
	持久会话: "持久会话",
	消息提醒: "消息提醒",
	暂不可用: "暂不可用",
	changed: "changed",
	有新版本: "有新版本",
	审批与文件投递: "审批与文件投递",
	"插件已安装，可在“已安装”中配置和管理。": "插件已安装，可在“已安装”中配置和管理。",
	"把 Sunday 接入 QQ 私聊与群聊，保留会话、审批续跑与文件投递。": "把 Sunday 接入 QQ 私聊与群聊，保留会话、审批续跑与文件投递。",
	"读取视频字幕、整理值得看的内容，生成日报并发送提醒。": "读取视频字幕、整理值得看的内容，生成日报并发送提醒。",
	"Assistant 显示": "Assistant 显示",
	"只影响界面显示：是否用气泡、是否自动拆分，以及显示的名称与头像；对话记录、上下文和消息协议都不变。": "只影响界面显示：是否用气泡、是否自动拆分，以及显示的名称与头像；对话记录、上下文和消息协议都不变。",
	"Assistant 可选择是否使用消息气泡，开启后回复以气泡呈现，关闭时保持无边框正文。": "Assistant 可选择是否使用消息气泡，开启后回复以气泡呈现，关闭时保持无边框正文。",
	使用消息气泡: "使用消息气泡",
	"自动气泡拆分会把一条长回复按段落与标题拆成多个气泡；代码块、公式和表格保持完整，关闭后整条回复只显示为一个气泡。": "自动气泡拆分会把一条长回复按段落与标题拆成多个气泡；代码块、公式和表格保持完整，关闭后整条回复只显示为一个气泡。",
	自动气泡拆分: "自动气泡拆分",
	"显示名称：留空时使用默认名称（Assistant）。": "显示名称：留空时使用默认名称（Assistant）。",
	"例如 Sunday": "例如 Sunday",
	"头像：上传一张图片并调整裁切；留空时显示名称首字母。": "头像：上传一张图片并调整裁切；留空时显示名称首字母。",
	头像: "头像",
	"例如 https://example.com/avatar.png": "例如 https://example.com/avatar.png",
	图层: "图层",
	元素: "元素",
	未分层: "未分层",
	"在「{0}」内": "在「{0}」内",
	父层自动: "父层自动",
	"父层 z={0}": "父层 z={0}",
	"自动层（按文档顺序，后绘制的在上）": "层内自动子层（同一块里按文档顺序，后绘制的在上）",
	关闭编辑器: "关闭编辑器",
	收起面板: "收起面板",
	展开面板: "展开面板",
	编辑模式: "编辑模式",
	"编辑模式已关闭，界面可正常操作。": "编辑模式已关闭，界面可正常操作。",
	不保存修改并退出: "不保存修改并退出",
	"在界面上点选组件，或从下面选择。": "在界面上点选组件，或从下面选择。",
	"正在预览真实界面，修改会立即生效。": "正在预览真实界面，修改会立即生效。",
	属性: "属性",
	"先选择一个组件。": "先选择一个组件。",
	"这个组件是业务入口，只能调整外观，不能移动或隐藏。": "这个组件是业务入口，只能调整外观，不能移动或隐藏。",
	文字颜色: "文字颜色",
	背景颜色: "背景颜色",
	"自动（跟随页面）": "自动（跟随页面）",
	锚点: "锚点",
	横向: "横向",
	纵向: "纵向",
	不锚定: "不锚定",
	横向锚点: "横向锚点",
	纵向锚点: "纵向锚点",
	横向距离: "横向距离",
	纵向距离: "纵向距离",
	"锚点=到父容器某条边的距离，不会小于 0。": "锚点=到父容器某条边的距离，不会小于 0。",
	自定义颜色: "自定义颜色",
	透明: "透明",
	主区域底色: "主区域底色",
	主区域柔和底色: "主区域柔和底色",
	应用底色: "应用底色",
	输入区底色: "输入区底色",
	控件底色: "控件底色",
	背景颜色令牌无效: "背景颜色令牌无效",
	圆角: "圆角",
	间距: "间距",
	字号: "字号",
	层级: "层级",
	"显示/隐藏图层": "显示/隐藏图层",
	"锁定/解锁图层": "锁定/解锁图层",
	"第 {0} 层": "第 {0} 层",
	显示: "显示",
	清除这个组件的修改: "清除这个组件的修改",
	有未发布修改: "有未发布修改",
	已同步: "已同步",
	发布: "发布",
	受保护: "受保护",
	仅外观: "仅外观",
	可编辑: "可编辑",
	"文件不是有效的主题 JSON": "文件不是有效的主题 JSON",
	编辑布局: "编辑布局",
	打开编辑器: "打开编辑器",
	"进入可视化编辑器，调整组件的颜色、背景、圆角、字号与层级；修改会立即预览，发布后保存。": "进入可视化编辑器，调整组件的颜色、背景、圆角、字号与层级；修改会立即预览，发布后保存。",
	基础样式: "基础样式",
	窄于: "窄于",
	按当前宽度加断点: "按当前宽度加断点",
	删除这个断点: "删除这个断点",
	"正在编辑窄屏覆盖，只影响该宽度以下。": "正在编辑窄屏覆盖，只影响该宽度以下。",
	"正在编辑这一条，只影响它自己。": "正在编辑这一条，只影响它自己。",
	横向位置: "横向位置",
	纵向位置: "纵向位置",
	背景素材: "背景素材",
	选择图片: "选择图片",
	更换图片: "更换图片",
	图片位置: "图片位置",
	图片缩放: "图片缩放",
	拖动九宫格选择图片显示的部分: "拖动九宫格选择图片显示的部分",
	"九宫格就是实际显示的部分，拖动可直接改取景。": "九宫格就是实际显示的部分，拖动可直接改取景。",
	模板样式: "模板样式",
	允许溢出组件: "允许溢出组件",
	"图片过大，单张不能超过 1.5MB": "图片过大，单张不能超过 1.5MB",
	图片读取失败: "图片读取失败",
	对齐与分布: "对齐与分布",
	右对齐: "右对齐",
	垂直居中: "垂直居中",
	底对齐: "底对齐",
	水平分布: "水平分布",
	垂直分布: "垂直分布",
	top: "top",
	right: "right",
	bottom: "bottom",
	left: "left",
	上: "上",
	右: "右",
	下: "下",
	左: "左",
	颜色样式: "颜色样式",
	纯色: "纯色",
	渐变: "渐变",
	玻璃: "玻璃",
	高透: "高透",
	低透: "低透",
	高透玻璃: "高透玻璃",
	低透玻璃: "低透玻璃",
	玻璃样式: "玻璃样式",
	"整个区域换成现成玻璃材质，不再单独调色。": "整个区域换成现成玻璃材质，不再单独调色。",
	适应方式: "适应方式",
	铺满: "铺满",
	完整显示: "完整显示",
	平铺: "平铺",
	拉伸: "拉伸",
	"支持 PNG、JPEG、GIF、WebP、AVIF、SVG；动图会照常播放。": "支持 PNG、JPEG、GIF、WebP、AVIF、SVG；动图会照常播放。",
	实验性功能: "实验性功能",
	实验性: "实验性",
	"分屏文件预览（实验性）": "分屏文件预览（实验性）",
	"图片、音视频、PDF、Office 与 Markdown 文件会在内置分屏里直接打开。功能仍在完善，遇到显示异常可以关闭，改回默认应用打开。": "图片、音视频、PDF、Office 与 Markdown 文件会在内置分屏里直接打开。功能仍在完善，遇到显示异常可以关闭，改回默认应用打开。",
	玻璃材质: "玻璃材质",
	"开启后整个区域变成玻璃表面，上面的颜色、渐变或图片就是它的着色。": "开启后整个区域变成玻璃表面，上面的颜色、渐变或图片就是它的着色。",
	底色: "底色",
	上传图片: "上传图片",
	缩放: "缩放",
	请选择图片文件: "请选择图片文件",
	"图片不能超过 12 MB": "图片不能超过 12 MB",
	"图片读取失败，请换一张再试": "图片读取失败，请换一张再试",
	"这张图片打不开，请换一张再试": "这张图片打不开，请换一张再试",
	"无法处理这张图片，请换一张再试": "无法处理这张图片，请换一张再试",
	拖动图片调整裁切位置: "拖动图片调整裁切位置",
	"拖动图片调整位置，用滑块缩放；圆圈内就是头像实际显示的部分。": "拖动图片调整位置，用滑块缩放；圆圈内就是头像实际显示的部分。",
	头像大小: "头像大小",
	圆角率: "圆角率",
	分组名称: "分组名称",
	"删除分组 {0}": "删除分组 {0}",
	"删除分组？": "删除分组？",
	所属分组: "所属分组",
	按分组筛选: "按分组筛选",
	新建分组: "新建分组",
	核心: "核心",
	移动到分组: "移动到分组",
	管理分组: "管理分组",
	"还没有分组。新建一个，把技能归类到瀑布流的各个分区。": "还没有分组。新建一个，把技能归类到瀑布流的各个分区。",
	"这个分组还没有技能。在卡片下方的分组菜单里把技能移进来。": "这个分组还没有技能。在卡片下方的分组菜单里把技能移进来。",
	重命名分组: "重命名分组",
	按事件筛选: "按事件筛选",
	"这个事件下没有 Hook。切回「全部」看看其他事件。": "这个事件下没有 Hook。切回「全部」看看其他事件。",
	"会话「{0}」已完成，点击打开": "会话「{0}」已完成，点击打开",
	"会话「{0}」执行失败，点击打开": "会话「{0}」执行失败，点击打开",
	打开会话: "打开会话",
	桌宠: "桌宠",
	"展开其余 {0} 项": "展开其余 {0} 项",
	部分文件不存在: "部分文件不存在",
	"调用 {0} 次": "调用 {0} 次",
	尚未调用: "尚未调用",
	"总调用 {0} 次": "总调用 {0} 次",
	关闭分屏: "关闭分屏",
	关闭最小屏: "关闭最小屏",
	"内置浏览器还没就绪（宿主尚未注册浏览器入口）": "内置浏览器还没就绪（宿主尚未注册浏览器入口）",
	内置浏览器需要在桌面应用里使用: "内置浏览器需要在桌面应用里使用",
	"分屏 · {0} 个，已折叠（窗口太小）": "分屏 · {0} 个，已折叠（窗口太小）",
	"分屏已折叠 · {0} 块": "分屏已折叠 · {0} 块",
	"可拖可缩的小窗，不动当前布局": "可拖可缩的小窗，不动当前布局",
	"呈现形式：{0}": "呈现形式：{0}",
	在当前页打开链接: "在当前页打开链接",
	"当前窗口放不下分屏：可先开启紧凑分屏，或把窗口调宽后重试": "当前窗口放不下分屏：可先开启紧凑分屏，或把窗口调宽后重试",
	打开浏览器: "打开浏览器",
	"把标签拖到这里，或者直接打开内容": "把标签拖到这里，或者直接打开内容",
	把网页提回前面: "把网页提回前面",
	把网页置底: "把网页置底（框留着）",
	"拖动中段调整 · 吸附 25/50/75（Alt 关闭）· 双击均分 · 右键更多操作 · Esc 撤回": "拖动中段调整 · 吸附 25/50/75（Alt 关闭）· 双击均分 · 右键更多操作 · Esc 撤回",
	放回分屏: "放回分屏",
	"无法读取剪贴板，请先复制一个链接": "无法读取剪贴板，请先复制一个链接",
	暂不提示: "暂不提示",
	松手放下: "松手放下",
	"正在聚焦 {0}": "正在聚焦 {0}",
	"没有找到 http(s) 链接": "没有找到 http(s) 链接",
	浏览器: "浏览器",
	"窗口太小，分屏已折叠": "窗口太小，分屏已折叠",
	"窗口太小，分屏已折叠 · 点一下启用紧凑分屏": "窗口太小，分屏已折叠 · 点一下启用紧凑分屏",
	"窗口放不下，分屏已收成折叠条": "窗口放不下，分屏已收成折叠条",
	紧凑分屏: "紧凑分屏",
	"紧凑分屏 {0}px": "紧凑分屏 {0}px",
	"聚焦 {0}": "聚焦 {0}",
	这块分屏还空着: "这块分屏还空着",
	"这块屏已经到最小宽度，再拖也放不下": "这块屏已经到最小宽度，再拖也放不下",
	退出紧凑分屏: "退出紧凑分屏",
	"退出聚焦 (Esc)": "退出聚焦 (Esc)",
	"需要 {0}px，当前 {1}px": "需要 {0}px，当前 {1}px",
	页面缩放: "页面缩放",
	"页面缩放 · 点击还原 100%": "页面缩放 · 点击还原 100%",
	打开内容: "打开内容",
	"打开内容…": "打开内容…",
	辅助对话: "辅助对话",
	文本编辑器: "文本编辑器",
	未命名: "未命名",
	文件预览: "文件预览",
	文件树: "文件树",
	向右分屏: "向右分屏",
	向下分屏: "向下分屏",
	两列: "两列",
	两行: "两行",
	左主右双: "左主右双",
	四格: "四格",
	退出聚焦: "退出聚焦",
	聚焦当前屏: "聚焦当前屏",
	恢复分屏: "恢复分屏",
	收起分屏: "收起分屏",
	关闭当前屏: "关闭当前屏",
	标签操作: "标签操作",
	移到右侧新分屏: "移到右侧新分屏",
	移到下方新分屏: "移到下方新分屏",
	"移到分屏 {0}": "移到分屏 {0}",
	关闭标签: "关闭标签",
	合并这两块分屏: "合并这两块分屏",
	交换这两块分屏: "交换这两块分屏",
	分屏边界: "分屏边界",
	"分屏 {0}": "分屏 {0}",
	拖动角新建分屏: "拖动角新建分屏",
	调整分屏大小: "调整分屏大小",
	分屏标签: "分屏标签",
	"关闭 {0}": "关闭 {0}",
	查看其他屏: "查看其他屏",
	悬浮浏览器: "悬浮浏览器",
	以悬浮窗打开: "以悬浮窗打开",
	收回分屏: "收回分屏",
	"只有网页可以在分屏 / 全屏 / 悬浮之间切换": "只有网页可以在分屏 / 全屏 / 悬浮之间切换",
	"先打开一个网页，再切换呈现形式": "先打开一个网页，再切换呈现形式",
	"先在分屏里打开一个网页，再切换呈现形式": "先在分屏里打开一个网页，再切换呈现形式",
	关闭这个悬浮窗: "关闭这个悬浮窗",
	呈现形式: "呈现形式",
	"呈现形式：{0} · 点击切换": "呈现形式：{0} · 点击切换",
	"呈现形式：{0} · Ctrl+Shift+M 循环": "呈现形式：{0} · Ctrl+Shift+M 循环",
	文件互传: "文件互传",
	收到的文件: "收到的文件",
	打开所在文件夹: "打开所在文件夹",
	未命名文件: "未命名文件",
	等待对方接受: "等待对方接受",
	传输中: "传输中",
	直连: "直连",
	经中继: "经中继",
	正在判定: "正在判定",
	接收: "接收",
	新: "新",
	"来自 {0}": "来自 {0}",
	"对方不在可信设备名单里，可能已被撤销授权。重新配对后再发送。": "对方不在可信设备名单里，可能已被撤销授权。重新配对后再发送。",
	"文件名不合法（空名、包含 .. 或系统保留名），换一个名字再发。": "文件名不合法（空名、包含 .. 或系统保留名），换一个名字再发。",
	"传输参数不符合约定（块序号或块大小不对），这一次已被丢弃。": "传输参数不符合约定（块序号或块大小不对），这一次已被丢弃。",
	"文件超过单文件 8 GiB 上限，请先分割再发。": "文件超过单文件 8 GiB 上限，请先分割再发。",
	"这次传输已经不在进行中（可能已过期或已被取消）。": "这次传输已经不在进行中（可能已过期或已被取消）。",
	"同时在传的文件太多，等这一批传完再发。": "同时在传的文件太多，等这一批传完再发。",
	"写盘失败：对方磁盘已满，或接收目录不可写。": "写盘失败：对方磁盘已满，或接收目录不可写。",
	"收发字节数与约定不一致，文件不完整，已丢弃。": "收发字节数与约定不一致，文件不完整，已丢弃。",
	"长时间没有新数据，传输已中断。": "长时间没有新数据，传输已中断。",
	"传输已取消。": "传输已取消。",
	"对方拒绝了这次传输。": "对方拒绝了这次传输。",
	"传输出错，稍后可以重试。": "传输出错，稍后可以重试。",
	"这条记录没有落盘路径。": "这条记录没有落盘路径。",
	"还没有传输记录。在文件上点「发送到设备」就能开始。": "还没有传输记录。在文件上点「发送到设备」就能开始。",
	"还没收到过文件。对端发过来的文件会出现在这里。": "还没收到过文件。对端发过来的文件会出现在这里。",
	"这次发送不是本窗口发起的，重新从文件那里再发一次。": "这次发送不是本窗口发起的，重新从文件那里再发一次。",
	"未配对 · 先在这台设备上扫码配对": "未配对 · 先在这台设备上扫码配对",
	"离线 · 打开对方设备上的远程连接后再发": "离线 · 打开对方设备上的远程连接后再发",
	"在线 · {0}": "在线 · {0}",
	"没有选中文件。": "没有选中文件。",
	"只支持发送本机文件，这个路径在本机打不开。": "只支持发送本机文件，这个路径在本机打不开。",
	"文件超过单文件 8 GiB 上限，请先分割。": "文件超过单文件 8 GiB 上限，请先分割。",
	"还没有可选设备。": "还没有可选设备。",
	"这台设备还没配对，不能接收文件。": "这台设备还没配对，不能接收文件。",
	"这台设备当前离线，等它连上再发。": "这台设备当前离线，等它连上再发。",
	"文件较大，传输期间保持两台设备都在线。": "文件较大，传输期间保持两台设备都在线。",
	"这次走中继，速度会慢一些。": "这次走中继，速度会慢一些。",
	发送到设备: "发送到设备",
	选择一台设备: "选择一台设备",
	无法发送: "无法发送",
	"这台电脑上还没有配对的设备。先在「设备连接」里配对。": "这台电脑上还没有配对的设备。先在「设备连接」里配对。",
	"发送没有开始：{0}": "发送没有开始：{0}",
	"发送没有开始。": "发送没有开始。",
	"正在读取设备…": "正在读取设备…",
	"发送需要在桌面应用里使用。": "发送需要在桌面应用里使用。",
	"这台设备没有地址票，先在「设备连接」里重新扫码配对。": "这台设备没有地址票，先在「设备连接」里重新扫码配对。",
	"发送中：{0}": "发送中：{0}",
	"这个语言暂时不支持翻译：{0}": "这个语言暂时不支持翻译：{0}",
	"目标语言不能选「自动检测」。": "目标语言不能选「自动检测」。",
	"原文和目标语言相同，不需要翻译。": "原文和目标语言相同，不需要翻译。",
	"这块区域里没有可翻译的文字。": "这块区域里没有可翻译的文字。",
	"这台机器上还没有可用的文本模型。先在「设置 → 模型」里加一个，再回来翻译。": "这台机器上还没有可用的文本模型。先在「设置 → 模型」里加一个，再回来翻译。",
	"读不到模型目录：{0}": "读不到模型目录：{0}",
	后端没有返回这次调用的编号: "后端没有返回这次调用的编号",
	"模型没有返回译文，可以换一个模型再试。": "模型没有返回译文，可以换一个模型再试。",
	"这次翻译失败了，可以换一个模型再试。": "这次翻译失败了，可以换一个模型再试。",
	"翻译等待超时（{0} 秒）：模型一直没返回结果。": "翻译等待超时（{0} 秒）：模型一直没返回结果。",
	"翻译需要在桌面应用里运行。": "翻译需要在桌面应用里运行。",
	原文语言: "原文语言",
	目标语言: "目标语言",
	"正在翻译…": "正在翻译…",
	"用 {0} 翻译 · 译文属于不可信内容": "用 {0} 翻译 · 译文属于不可信内容",
	译文属于不可信内容: "译文属于不可信内容",
	填入说明: "填入说明",
	"复制没成功：点一下下面这段译文全选，按 Ctrl+C 复制": "复制没成功：点一下下面这段译文全选，按 Ctrl+C 复制",
	"模型返回的行数和原文对不上，逐行对照暂时不可用。": "模型返回的行数和原文对不上，逐行对照暂时不可用。",
	自动检测: "自动检测",
	简体中文: "简体中文",
	繁體中文: "繁體中文",
	English: "英语",
	日本語: "日语",
	한국어: "韩语",
	"已开始发送：{0}": "已开始发送：{0}",
	切换工作区布局: "切换工作区布局",
	切换到别的子代理: "切换到别的子代理",
	还没有其他子代理: "还没有其他子代理",
	切换主内容: "切换主内容",
	内容类型: "内容类型",
	打开方式: "打开方式",
	设为主区: "设为主区",
	打开为浮层: "打开为浮层",
	固定到工作区: "固定到工作区",
	已打开的内容: "已打开的内容",
	主内容: "主内容",
	固定: "固定",
	"固定到这里？": "固定到这里？",
	"解除固定（恢复浮层）": "解除固定（恢复浮层）",
	"固定为分屏区域…": "固定为分屏区域…",
	"Agent 对话": "Agent 对话",
	在主区打开浏览器: "在主区打开浏览器",
	在主区打开资料库: "在主区打开资料库",
	早上好: "早上好",
	下午好: "下午好",
	晚上好: "晚上好",
	"输入网址开始，或者把想查的东西写在这里": "输入网址开始，或者把想查的东西写在这里",
	搜索或输入网址: "搜索或输入网址",
	隐藏问候语: "隐藏问候语",
	网页: "网页",
	回到输入栏: "回到输入栏",
	打开分屏文件树: "打开分屏文件树",
	打开资料库页面: "打开资料库页面",
	"上一个网页还在打开，稍等一下再试": "上一个网页还在打开，稍等一下再试",
	"这块分屏还没有空间显示网页：把窗口拉宽或把分屏拉大，网页就会在这里打开": "这块分屏还没有空间显示网页：把窗口拉宽或把分屏拉大，网页就会在这里打开",
	"打开网页超时（15 秒没有回应）": "打开网页超时（15 秒没有回应）",
	置顶此窗口: "置顶此窗口",
	"收起窗口（内容不丢失）": "收起窗口（内容不丢失）",
	"收起的窗口 ({0})": "收起的窗口 ({0})",
	与主区互换: "与主区互换",
	"关闭浮层（内容保留）": "关闭浮层（内容保留）",
	"无法固定：窗口放不下": "无法固定：窗口放不下",
	"无法固定：分屏数量已达上限": "无法固定：分屏数量已达上限",
	拖动调整大小: "拖动调整大小",
	首页设置: "首页设置",
	问候语: "问候语",
	"Browser 应用": "Browser 应用",
	快捷入口: "快捷入口",
	隐藏快捷入口: "隐藏快捷入口",
	后退: "后退",
	前进: "前进",
	停止加载: "停止加载",
	网页地址: "网页地址",
	更多: "更多",
	"更多 · 当前会话 {0}": "更多 · 当前会话 {0}",
	页面: "页面",
	页内查找: "页内查找",
	缩小: "缩小",
	"页面缩放 {0}": "页面缩放 {0}",
	"点击还原 100% · Ctrl+0": "点击还原 100% · Ctrl+0",
	放大: "放大",
	用默认浏览器打开: "用默认浏览器打开",
	交给系统里的浏览器: "交给系统里的浏览器",
	清理该站点数据: "清理该站点数据",
	"Cookie、localStorage、IndexedDB、Service Worker；缓存不动": "Cookie、localStorage、IndexedDB、Service Worker；缓存不动",
	还没有可清理的站点: "还没有可清理的站点",
	清除证书放行记忆: "清除证书放行记忆",
	"「继续访问」在本会话内会被记住，这里可以立刻失效": "「继续访问」在本会话内会被记住，这里可以立刻失效",
	还没有需要放行的站点: "还没有需要放行的站点",
	标签: "标签",
	新建标签: "新建标签",
	在同一块分屏里开一个新标签: "在同一块分屏里开一个新标签",
	这块浏览器不支持新建标签: "这块浏览器不支持新建标签",
	临时会话标签: "临时会话标签",
	"关掉即清空，不留站点数据": "关掉即清空，不留站点数据",
	临时会话在本版本不可用: "临时会话在本版本不可用",
	恢复关闭的标签: "恢复关闭的标签",
	"呈现 · {0}": "呈现 · {0}",
	分屏: "分屏",
	当前: "当前",
	"与对话并存，比例可拖": "与对话并存，比例可拖",
	聚焦全屏: "聚焦全屏",
	"内容铺满，对话退成窄条 · Ctrl+Shift+F，Esc 退出": "内容铺满，对话退成窄条 · Ctrl+Shift+F，Esc 退出",
	悬浮窗: "悬浮窗",
	"可拖可缩的小窗，不动当前布局 · Ctrl+Shift+M 循环 · Ctrl+Shift+D 置底": "可拖可缩的小窗，不动当前布局 · Ctrl+Shift+M 循环 · Ctrl+Shift+D 置底",
	收起对话: "收起对话",
	展开对话: "展开对话",
	"全屏时对话退成窄条，这里让它长高一点": "全屏时对话退成窄条，这里让它长高一点",
	下载: "下载",
	下载列表: "下载列表",
	收起下载列表: "收起下载列表",
	诊断: "诊断",
	检查越权通道: "检查越权通道",
	"验证网页拿不到 Tauri 接口（仅开发版）": "验证网页拿不到 Tauri 接口（仅开发版）",
	还没有网页: "还没有网页",
	菜单打开时网页暂时让位: "菜单打开时网页暂时让位",
	切换运行模式: "切换运行模式",
	"配对后，手机可以接手这台电脑上的会话。": "配对后，手机可以接手这台电脑上的会话。",
	有设备等待确认配对: "有设备等待确认配对",
	待确认设备: "待确认设备",
	"用 Sunday M 扫码后在这台电脑上确认配对。二维码 5 分钟内有效，每张仅供一台设备申请。": "用 Sunday M 扫码后在这台电脑上确认配对。二维码 5 分钟内有效，每张仅供一台设备申请。",
	"相机对不上焦时，复制配对码发到手机上粘贴也能连。": "相机对不上焦时，复制配对码发到手机上粘贴也能连。",
	"二维码生成失败。可以重试，或复制配对码。": "二维码生成失败。可以重试，或复制配对码。",
	"复制失败，请手动选中配对码。": "复制失败，请手动选中配对码。",
	复制配对码: "复制配对码",
	停止本次远程访问: "停止本次远程访问",
	启动时自动开启远程访问: "启动时自动开启远程访问",
	"二维码 {0} 秒后失效": "二维码 {0} 秒后失效",
	"二维码已过期，请重新生成": "二维码已过期，请重新生成",
	生成配对二维码: "生成配对二维码",
	重新生成: "重新生成",
	文档列表读取失败: "文档列表读取失败",
	没有随包文档: "没有随包文档",
	"这个版本没有随包文档。": "这个版本没有随包文档。",
	"Wiki 是随安装包分发的只读文档；重装或更新后再看。": "Wiki 是随安装包分发的只读文档；重装或更新后再看。",
	进入方案: "进入方案",
	"所有项目的方案都在这里 — 选一个项目进去看。": "所有项目的方案都在这里 — 选一个项目进去看。",
	"还没有项目 — 先建一个项目，方案会写进它的「方案」文件夹。": "还没有项目 — 先建一个项目，方案会写进它的「方案」文件夹。",
	先进入一个项目的方案: "先进入一个项目的方案",
	搜索位置: "搜索位置",
	"全局与各项目的记忆都在这里 — 选一个位置进去看。": "全局与各项目的记忆都在这里 — 选一个位置进去看。",
	打开全局记忆: "打开全局记忆",
	先进入一个位置: "先进入一个位置",
	"还没有项目 — 先建一个项目，资料库会把文件归到它下面。": "还没有项目 — 先建一个项目，资料库会把文件归到它下面。",
	"专题 · {0}": "专题 · {0}",
	未分类: "未分类",
	设计状态: "设计状态",
	草案: "草案",
	生效: "生效",
	已归档: "已归档",
	已废弃: "已废弃",
	实施状态: "实施状态",
	未实施: "未实施",
	实施中: "实施中",
	待验收: "待验收",
	已验收: "已验收",
	专题: "专题",
	保存信息: "保存信息",
	复制全文: "复制全文",
	全部专题: "全部专题",
	实施: "实施",
	排序: "排序",
	最近修改: "最近修改",
	"类型（可选）": "类型（可选）",
	"未分类 — 先写内容，之后再定": "未分类 — 先写内容，之后再定",
	"PRD · 产品需求文档": "PRD · 产品需求文档",
	"SPEC · 技术规范": "SPEC · 技术规范",
	"DESIGN · 设计方案": "DESIGN · 设计方案",
	"RESEARCH · 调研方案": "RESEARCH · 调研方案",
	"EXP · 实验方案": "EXP · 实验方案",
	"PLAN · 实施方案": "PLAN · 实施方案",
	"AUDIT · 审查方案": "AUDIT · 审查方案",
	"REPORT · 结果报告": "REPORT · 结果报告",
	"ARCH · 架构设计": "ARCH · 架构设计",
	"ADR · 架构决策记录": "ADR · 架构决策记录",
	"RFC · 提案与讨论": "RFC · 提案与讨论",
	"POC · 概念验证": "POC · 概念验证",
	"TEST · 测试方案": "TEST · 测试方案",
	"MIG · 迁移方案": "MIG · 迁移方案",
	"SOP · 标准操作流程": "SOP · 标准操作流程",
	"RCA · 根因分析": "RCA · 根因分析",
	讨论: "讨论",
	"和助手讨论这份方案的目标、范围与前提": "和助手讨论这份方案的目标、范围与前提",
	审查: "审查",
	请助手审查方案的合理性与可行性: "请助手审查方案的合理性与可行性",
	修订: "修订",
	"按新想法修订这份方案，不重复创建": "按新想法修订这份方案，不重复创建",
	"按这份方案开工，在新会话里推进": "按这份方案开工，在新会话里推进",
	检查落实情况: "检查落实情况",
	对照方案核对实际做到了哪一步: "对照方案核对实际做到了哪一步",
	"与 Agent 讨论": "与 Agent 讨论",
	审查方案: "审查方案",
	"围绕它的目标、范围、约束与未答问题和我讨论；没定的事先问，不要替我拍板。": "围绕它的目标、范围、约束与未答问题和我讨论；没定的事先问，不要替我拍板。",
	"审查它的目标、范围、约束与可执行性，指出遗漏、矛盾与过度设计；有问题写回方案或同专题的审查记录，不只给口头评价。": "审查它的目标、范围、约束与可执行性，指出遗漏、矛盾与过度设计；有问题写回方案或同专题的审查记录，不只给口头评价。",
	"按我这次的要求修订它：只改要求的部分，其余保持原样；有冲突的地方一并修正并告诉我。": "按我这次的要求修订它：只改要求的部分，其余保持原样；有冲突的地方一并修正并告诉我。",
	"对照它核实实际落实情况：检查文件、测试与运行结果，逐条给出 PASS / PARTIAL / FAIL / UNVERIFIED / BLOCKED 和证据；没有证据的不算完成。": "对照它核实实际落实情况：检查文件、测试与运行结果，逐条给出 PASS / PARTIAL / FAIL / UNVERIFIED / BLOCKED 和证据；没有证据的不算完成。",
	"先用 read_file 读回这份方案（{0}）。": "先用 read_file 读回这份方案（{0}）。",
	"先用 read_file 读回这份方案，它属于项目「{0}」，存放在 {1}（当前项目之外，读取需要先申请访问批准）。": "先用 read_file 读回这份方案，它属于项目「{0}」，存放在 {1}（当前项目之外，读取需要先申请访问批准）。",
	"对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。": "对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。",
	"处理方案《{0}》。": "处理方案《{0}》。",
	"方案文件的修改写回它原来的位置，不要另建一份。": "方案文件的修改写回它原来的位置，不要另建一份。",
	当前环境不支持选择文件: "当前环境不支持选择文件",
	全局搜索: "全局搜索",
	返回设置: "返回设置",
	配对码: "配对码",
	粘贴长码: "粘贴长码",
	配对长码: "配对长码",
	还没有项目: "还没有项目",
	"项目保存工作目录、会话和运行配置。": "项目保存工作目录、会话和运行配置。",
	"仅向可信设备出示，配对后此码失效": "仅向可信设备出示，配对后此码失效",
	出示我的配对码: "出示我的配对码",
	只与可信设备配对: "只与可信设备配对",
	"在另一台设备上打开 Sunday，扫码连接这台电脑。": "在另一台设备上打开 Sunday，扫码连接这台电脑。",
	"在哪里找到配对码？": "在哪里找到配对码？",
	"在电脑上出示，手机或平板扫码": "在电脑上出示，手机或平板扫码",
	"在电脑的 Sunday 里打开「我的配对码」": "在电脑的 Sunday 里打开「我的配对码」",
	"在电脑的「设备连接」里，点本机卡片上的「连接此设备」。": "在电脑的「设备连接」里，点本机卡片上的「连接此设备」。",
	我的配对码: "我的配对码",
	或输入对方的配对码: "或输入对方的配对码",
	扫码配对: "扫码配对",
	放大二维码: "放大二维码",
	查看电脑配对码: "查看电脑配对码",
	"用手机或平板扫码，或复制完整配对码到另一台设备，再在出码电脑上确认。": "用手机或平板扫码，或复制完整配对码到另一台设备，再在出码电脑上确认。",
	电脑配对码: "电脑配对码",
	粘贴完整配对码: "粘贴完整配对码",
	设备配对: "设备配对",
	"请用另一台设备扫码，或复制下方配对码": "请用另一台设备扫码，或复制下方配对码",
	"请输入电脑上显示的完整配对码。": "请输入电脑上显示的完整配对码。",
	这台电脑: "这台电脑",
	连接其他设备: "连接其他设备",
	配对: "配对",
	配对帮助: "配对帮助",
	"等待确认超时，请重新配对。": "等待确认超时，请重新配对。",
	"正在打开相机…": "正在打开相机…",
	用刚才的配对码重试: "用刚才的配对码重试",
	"二维码生成失败。请重试，或使用配对码。": "二维码生成失败。请重试，或使用配对码。",
	回到此窗口查看二维码: "回到此窗口查看二维码",
	"当前版本不能代这台设备取码。请在该设备上打开「设备连接」。": "当前版本不能代这台设备取码。请在该设备上打开「设备连接」。",
	显示配对码: "显示配对码",
	"正在准备二维码…": "正在准备二维码…",
	重置配对码: "重置配对码",
	连接此设备: "连接此设备",
	设备连接: "设备连接",
	重新读取: "重新读取",
	"配对码已更新，请再点一次复制。": "配对码已更新，请再点一次复制。",
	"正在读取配对码…": "正在读取配对码…",
	"复制失败，请手动选择配对码。": "复制失败，请手动选择配对码。",
	"这台电脑暂无可用配对码，请先处理电脑上的配对申请。": "这台电脑暂无可用配对码，请先处理电脑上的配对申请。",
	"这台电脑当前未连接，无法读取它的配对码。": "这台电脑当前未连接，无法读取它的配对码。",
	"无法读取这台电脑的配对码，请确认电脑端支持此功能。": "无法读取这台电脑的配对码，请确认电脑端支持此功能。",
	"正在使用另一台电脑，请切换后再读取配对码。": "正在使用另一台电脑，请切换后再读取配对码。",
	其他设备: "其他设备",
	这台手机: "这台手机",
	还没有其他已配对设备: "还没有其他已配对设备",
	"在对方电脑上打开「我的配对码」": "在对方电脑上打开「我的配对码」",
	"在对方电脑的 Sunday 中，点本机卡片上的「我的配对码」。": "在对方电脑的 Sunday 中，点本机卡片上的「我的配对码」。",
	本机更多操作: "本机更多操作",
	添加设备: "添加设备",
	刷新状态: "刷新状态",
	修改密码: "修改密码",
	远程桌面: "远程桌面",
	文件传输: "文件传输",
	已配对: "已配对",
	"已配对 · 远控密码已就绪": "已配对 · 远控密码已就绪",
	"已配对 · 当前连接": "已配对 · 当前连接",
	"已配对 · 已连接": "已配对 · 已连接",
	"已配对 · 当前使用": "已配对 · 当前使用",
	撤销配对: "撤销配对",
	本机设备: "本机",
	当前使用: "当前使用",
	正在使用其他设备: "正在使用其他设备",
	切到本机: "切到本机",
	切换工作设备: "切换工作设备",
	后台保持连接: "后台保持连接",
	"开启后会显示一条低优先级通知，减少系统在后台把连接挂起。": "开启后会显示一条低优先级通知，减少系统在后台把连接挂起。",
	"选择在哪里工作：这台手机，或一台配对过的电脑。": "选择在哪里工作：这台手机，或一台配对过的电脑。",
	更多操作: "更多操作",
	断开: "断开",
	只撤回远控: "只撤回远控",
	剪贴板: "剪贴板",
	允许此设备同步剪贴板: "允许此设备同步剪贴板",
	查看密码: "查看密码",
	等待手机配对: "等待手机配对",
	等待连接密码就绪: "等待连接密码就绪",
	允许连接本机: "允许连接本机",
	本机已停止接受连接: "本机已停止接受连接",
	允许其他设备连接本机: "允许其他设备连接本机",
	"启动 Sunday 时自动允许连接本机": "启动 Sunday 时自动允许连接本机",
	"停止接受连接？已连接本机的设备会断开，正在接收的文件会中断。配对和启动设置不变。": "停止接受连接？已连接本机的设备会断开，正在接收的文件会中断。配对和启动设置不变。",
	本机配对码: "本机配对码",
	输入对方配对码: "输入对方配对码",
	允许连接本机并显示配对码: "允许连接本机并显示配对码",
	"搜索供应商、网址或模型 ID": "搜索供应商、网址或模型 ID",
	更多供应商: "更多供应商",
	常用: "常用",
	"{0} 个模型": "{0} 个模型",
	显示更多: "显示更多",
	"搜索模型 ID": "搜索模型 ID",
	"以字母或数字开头，可含点、下划线和短横线，最多 128 位": "以字母或数字开头，可含点、下划线和短横线，最多 128 位",
	已有服务: "已有服务",
	下载运行组件: "下载运行组件",
	正在校验并准备组件: "正在校验并准备组件",
	检查部署方案: "检查部署方案",
	正在加载模型: "正在加载模型",
	"Strata 正在下载或加载模型": "Strata 正在下载或加载模型",
	下载显卡引擎: "下载显卡引擎",
	准备模型文件: "准备模型文件",
	正在校验本机模型: "正在校验本机模型",
	"含约 0.9 GB 的视觉配套文件，本次只启用文本。": "含约 0.9 GB 的视觉配套文件，本次只启用文本。",
	正在准备: "正在准备",
	无需下载模型: "无需下载模型",
	本地服务: "本地服务",
	本地模型: "本地模型",
	此设备: "此设备",
	"仅预览，不会安装或启动模型。": "仅预览，不会安装或启动模型。",
	"可以先返回，任务会在后台继续。": "可以先返回，任务会在后台继续。",
	"停止将中断当前生成，保留模型文件和配置。": "停止将中断当前生成，保留模型文件和配置。",
	已在模型目录中: "已在模型目录中",
	添加到模型目录: "添加到模型目录",
	模型来源: "模型来源",
	预计下载: "预计下载",
	磁盘可用: "磁盘可用",
	原文件: "原文件",
	"另需下载显卡引擎，大小未计入上方估算。": "另需下载显卡引擎，大小未计入上方估算。",
	运行组件目录: "运行组件目录",
	模型文件夹: "模型文件夹",
	重新选择: "重新选择",
	下载并启动: "下载并启动",
	启动: "启动",
	可用空间不足: "可用空间不足",
	"用显卡和内存协同推理。先看下载量，再决定是否启动。": "用显卡和内存协同推理。先看下载量，再决定是否启动。",
	模型版本: "模型版本",
	"检查不下载模型。缺少 Strata 组件时需下载约 64 MB。": "检查不下载模型。缺少 Strata 组件时需下载约 64 MB。",
	查看部署计划: "查看部署计划",
	"直接读取本机 GGUF，不复制原文件。请选择可信来源的模型。": "直接读取本机 GGUF，不复制原文件。请选择可信来源的模型。",
	运行方式: "运行方式",
	"首次启动需下载运行组件。": "首次启动需下载运行组件。",
	"选择 GGUF": "选择 GGUF",
	连接正在运行的服务: "连接正在运行的服务",
	"仅查询本机的模型列表。请确认服务可信，模型实际在本地运行。": "仅查询本机的模型列表。请确认服务可信，模型实际在本地运行。",
	检测模型: "检测模型",
	"仅添加所选型号，不切换当前对话。": "仅添加所选型号，不切换当前对话。",
	最近运行: "最近运行",
	准备启动: "准备启动",
	已添加本地模型: "已添加本地模型",
	管理本地模型: "管理本地模型",
	无需填写: "无需填写",
	保存失败: "保存失败",
	"选择已有账号的服务，或在这台电脑上运行模型。": "选择已有账号的服务，或在这台电脑上运行模型。",
	供应商与模型: "供应商与模型",
	调用台: "调用台",
	模型与供应商视图: "模型与供应商视图",
	"服务的模型列表已改变，请重新检测。": "服务的模型列表已改变，请重新检测。",
	部署千问: "部署千问",
	"导入 GGUF": "导入 GGUF",
	连接服务: "连接服务",
	可用显存: "可用显存",
	可用内存: "可用内存",
	工具调用通过: "工具调用通过",
	正在验证工具调用: "正在验证工具调用",
	"未通过工具测试，仍可用于对话。": "未通过工具测试，仍可用于对话。",
	"检测未完成，请稍后重试。": "检测未完成，请稍后重试。",
	"用于 Agent": "用于 Agent",
	"添加后，在对话的模型列表中选择它。不会替换当前模型。": "添加后，在对话的模型列表中选择它。不会替换当前模型。",
	"占用更小，适合先在这台电脑上试用。": "占用更小，适合先在这台电脑上试用。",
	"使用更高精度的权重，需要更多空间。": "使用更高精度的权重，需要更多空间。",
	未获取到设备信息: "未获取到设备信息",
	更改: "更改",
	"目录不可用，请重新选择。": "目录不可用，请重新选择。",
	"更改目录不会移动已有模型。": "更改目录不会移动已有模型。",
	"Agent 工具调用": "Agent 工具调用",
	"用随机样本验证模型能否调用工具并读回结果，不读取你的文件。": "用随机样本验证模型能否调用工具并读回结果，不读取你的文件。",
	重新检测: "重新检测",
	验证工具调用: "验证工具调用",
	"加入模型目录后即可在 Agent 对话中选择。是否能使用工具取决于模型。": "加入模型目录后即可在 Agent 对话中选择。是否能使用工具取决于模型。",
	"无法连接 Hugging Face 时，可优先使用 hf-mirror.com 镜像。": "无法连接 Hugging Face 时，可优先使用 hf-mirror.com 镜像。",
	优先使用镜像: "优先使用镜像",
	"此模型已停用。请先在模型目录中启用，再到对话里选择。": "此模型已停用。请先在模型目录中启用，再到对话里选择。",
	"在对话的模型列表中选择此模型即可。": "在对话的模型列表中选择此模型即可。",
	不使用: "不使用",
	"仅用 CPU": "仅用 CPU",
	"估计为 SSD": "估计为 SSD",
	"使用 hf-mirror.com 镜像": "使用 hf-mirror.com 镜像",
	"可用内存或系统提交额度不足，请先关闭闲置应用。": "可用内存或系统提交额度不足，请先关闭闲置应用。",
	含运行组件: "含运行组件",
	层数: "层数",
	"已有同名文件或目录异常，请更改文件夹。": "已有同名文件或目录异常，请更改文件夹。",
	"当前显示本地清单，可切回 Hugging Face 重试。": "当前显示本地清单，可切回 Hugging Face 重试。",
	"当前显示本地清单，可切换到 hf-mirror.com 重试。": "当前显示本地清单，可切换到 hf-mirror.com 重试。",
	"按固定版本下载。实际占用与驱动和输入长度有关。": "按固定版本下载。实际占用与驱动和输入长度有关。",
	无法访问: "无法访问",
	"无法读取内存余量，请刷新后重新检查。": "无法读取内存余量，请刷新后重新检查。",
	智能推荐: "智能推荐",
	暂不适合: "暂不适合",
	未连接: "未连接",
	本机已有: "本机已有",
	"本机已有文件，启动前重新校验。": "本机已有文件，启动前重新校验。",
	本机推荐: "本机推荐",
	"机械硬盘可以使用，改用 SSD 可缩短加载时间。": "机械硬盘可以使用，改用 SSD 可缩短加载时间。",
	查看更多: "查看更多",
	模型大小: "模型大小",
	"模型磁盘空间不足，请更改文件夹。": "模型磁盘空间不足，请更改文件夹。",
	正在下载并校验模型: "正在下载并校验模型",
	正在连接: "正在连接",
	版本已核对: "版本已核对",
	筛选模型: "筛选模型",
	线程: "线程",
	编程: "编程",
	请求受限: "请求受限",
	轻量: "轻量",
	"运行组件或临时目录所在磁盘空间不足。": "运行组件或临时目录所在磁盘空间不足。",
	适合本机: "适合本机",
	预计内存: "预计内存",
	预计新增磁盘占用: "预计新增磁盘占用",
	预计显存: "预计显存",
	"内存按完整权重留量，另为驱动保留至少 1 GiB 显存。": "内存按完整权重留量，另为驱动保留至少 1 GiB 显存。",
	"推荐基于当前可用资源。实际兼容性以启动结果为准。": "推荐基于当前可用资源。实际兼容性以启动结果为准。",
	使用镜像: "使用镜像",
	完成听写: "完成听写",
	语音输入: "语音输入",
	轻量中文: "轻量中文",
	中英混说: "中英混说",
	"请允许 Sunday 使用麦克风后重试。": "请允许 Sunday 使用麦克风后重试。",
	"没有找到麦克风，请连接后重试。": "没有找到麦克风，请连接后重试。",
	"此版本暂不支持本地听写。": "此版本暂不支持本地听写。",
	"麦克风不可用，请检查设备后重试。": "麦克风不可用，请检查设备后重试。",
	"下载中断，请检查网络或 Sunday 代理设置。": "下载中断，请检查网络或 Sunday 代理设置。",
	"无法保存语音包，请检查磁盘空间和写入权限。": "无法保存语音包，请检查磁盘空间和写入权限。",
	"语音包校验失败，请重新下载。": "语音包校验失败，请重新下载。",
	"没有听清，请靠近麦克风再试一次。": "没有听清，请靠近麦克风再试一次。",
	"本机识别超时，请稍后重试。": "本机识别超时，请稍后重试。",
	"无法启动本地听写，请重试。": "无法启动本地听写，请重试。",
	"请帮我整理今天的会议记录。": "请帮我整理今天的会议记录。",
	"语音输入 · 右键管理语音包": "语音输入 · 右键管理语音包",
	本地听写: "本地听写",
	正在连接麦克风: "正在连接麦克风",
	正在听写: "正在听写",
	正在整理文字: "正在整理文字",
	取消听写: "取消听写",
	"下载后可离线听写。只在本机识别，不保存录音。": "下载后可离线听写。只在本机识别，不保存录音。",
	"普通话 · 低占用": "普通话 · 低占用",
	"中文与英文 · 自动标点": "中文与英文 · 自动标点",
	开始听写: "开始听写",
	下载进度: "下载进度",
	关闭面板后可继续下载: "关闭面板后可继续下载",
	"说完点完成，文字会放进输入框，不会自动发送。": "说完点完成，文字会放进输入框，不会自动发送。",
	"正在加载语音包，可以直接说话。": "正在加载语音包，可以直接说话。",
	连续语音: "连续语音",
	"自动分段，文字保存在本机，不保存录音。": "自动分段，文字保存在本机，不保存录音。",
	"无法在本机保存语音文字，请检查磁盘空间和写入权限。": "无法在本机保存语音文字，请检查磁盘空间和写入权限。",
	"每轮自动分段，只留在本地。": "每轮自动分段，只留在本地。",
	下载连续语音组件: "下载连续语音组件",
	正在听你说: "正在听你说",
	"说完停一下，即可开始下一句。点完成会写入草稿。": "说完停一下，即可开始下一句。点完成会写入草稿。",
	保留已完成的文字: "保留已完成的文字",
	语音设置: "语音设置",
	语音识别: "语音识别",
	语音播报: "语音播报",
	"下载语音模块，在本机听写和播报。也可以稍后在设置里下载。": "下载语音模块，在本机听写和播报。也可以稍后在设置里下载。",
	"下一步：语音": "下一步：语音",
	"把麦克风里的话转成文字。": "把麦克风里的话转成文字。",
	"用 sunday 的声音读出回复。": "用 sunday 的声音读出回复。",
	"此设备不支持此语音模块。": "此设备不支持此语音模块。",
	"正在启动下载…": "正在启动下载…",
	正在后台准备语音模块: "正在后台准备语音模块",
	另一项下载正在进行: "另一项下载正在进行",
	"正在检查下载状态…": "正在检查下载状态…",
	"暂时无法准备语音模块，请重试。": "暂时无法准备语音模块，请重试。",
	"下载{module}": "下载{module}",
	示例语音: "示例语音",
	"你好，欢迎来到 sunday": "你好，欢迎来到 sunday",
	"示例语音暂不可用。": "示例语音暂不可用。",
	"随应用附带，无需下载模型。": "随应用附带，无需下载模型。",
	"离开这里，下载也会继续。可在设置的语音页面查看进度。": "离开这里，下载也会继续。可在设置的语音页面查看进度。",
	"下载被拒绝，请检查权限后重试。": "下载被拒绝，请检查权限后重试。",
	"无法读取语音下载状态，请重试。": "无法读取语音下载状态，请重试。",
	"约 {size} 下载量": "约 {size} 下载量",
	下载大小待确认: "下载大小待确认",
	"已下载 {received} / {total}": "已下载 {received} / {total}",
	"已缓存，无需下载": "已缓存，无需下载",
	"安装{module}": "安装{module}",
	"共享模型 {size}，CUDA 运行组件待定": "共享模型 {size}，CUDA 运行组件待定",
	应用与组件: "应用与组件",
	"下载在后台继续，随时回来查看。": "下载在后台继续，随时回来查看。",
	"{count} 个任务进行中": "{count} 个任务进行中",
	语音能力与应用更新: "语音能力与应用更新",
	文件下载: "文件下载",
	链接与浏览器文件: "链接与浏览器文件",
	"粘贴下载链接，或拖到这里": "粘贴下载链接，或拖到这里",
	"进行中 {count}": "进行中 {count}",
	"已完成 {count}": "已完成 {count}",
	筛选文件下载: "筛选文件下载",
	总速度: "总速度",
	总量待确认: "总量待确认",
	下载设置: "下载设置",
	下载详情: "下载详情",
	同时下载: "同时下载",
	同时下载数量: "同时下载数量",
	失败重试: "失败重试",
	失败重试次数: "失败重试次数",
	全局限速: "全局限速",
	全局下载限速: "全局下载限速",
	保存设置: "保存设置",
	开始下载: "开始下载",
	下载链接: "下载链接",
	更多选项: "更多选项",
	下载默认保存位置: "下载默认保存位置",
	自动使用链接中的文件名: "自动使用链接中的文件名",
	并行数量: "并行数量",
	本次限速: "本次限速",
	下载限速: "下载限速",
	"SHA-256（可选）": "SHA-256（可选）",
	下载完成后自动校验: "下载完成后自动校验",
	线路: "线路",
	下载线路: "下载线路",
	未命名下载: "未命名下载",
	双击打开文件: "双击打开文件",
	暂停下载: "暂停下载",
	继续下载: "继续下载",
	展开下载详情: "展开下载详情",
	收起下载详情: "收起下载详情",
	单任务限速: "单任务限速",
	下载速度限制: "下载速度限制",
	优先下载: "优先下载",
	校验文件: "校验文件",
	还没有完成的文件: "还没有完成的文件",
	还没有下载记录: "还没有下载记录",
	当前没有进行中的文件: "当前没有进行中的文件",
	"完成的文件会保留在这里。": "完成的文件会保留在这里。",
	"粘贴链接，或从浏览器开始下载。": "粘贴链接，或从浏览器开始下载。",
	"约 {count} 秒": "约 {count} 秒",
	"约 {count} 分钟": "约 {count} 分钟",
	等待传输: "等待传输",
	"下载失败，请检查链接或稍后重试": "下载失败，请检查链接或稍后重试",
	正在下载: "正在下载",
	正在校验: "正在校验",
	已是最新版本: "已是最新版本",
	安装更新: "安装更新",
	停止: "停止",
	准备: "准备",
	不限速: "不限速",
	"自动（跟随加速）": "自动（跟随加速）",
	直接连接: "直接连接",
	当前代理: "当前代理",
	"{count} 个": "{count} 个",
	"{count} 次": "{count} 次",
	下载失败: "下载失败",
	待恢复: "待恢复",
	跳过这段: "跳过这段",
	停止播报: "停止播报",
	继续播报: "继续播报",
	"暂时无法控制播报。": "暂时无法控制播报。",
	暂无可用的实时模型: "暂无可用的实时模型",
	语音与字幕: "语音与字幕",
	配置模型: "配置模型",
	字幕: "字幕",
	保留上次配置: "保留上次配置",
	切换: "切换",
	"会停止 {active}，再启动 {target}": "会停止 {active}，再启动 {target}",
	当前模型: "当前模型",
	所选模型: "所选模型",
	切换并启动: "切换并启动",
	未启动: "未启动",
	切换会停止当前模型: "切换会停止当前模型",
	切换将停止当前模型: "切换将停止当前模型",
	"原模型不会重新下载。预计大小仅含缺少的模型配套；运行组件另计，本机已有文件待校验。": "原模型不会重新下载。预计大小仅含缺少的模型配套；运行组件另计，本机已有文件待校验。",
	"原模型不会重新下载。本机已有的文件和运行组件待校验。": "原模型不会重新下载。本机已有的文件和运行组件待校验。",
	已用时: "已用时",
	开始对话: "开始对话",
	当前文件: "当前文件",
	当前阶段: "当前阶段",
	"当前页面无法打开对话，请在模型目录中选择此模型。": "当前页面无法打开对话，请在模型目录中选择此模型。",
	"新会话将直接使用此模型。": "新会话将直接使用此模型。",
	最近使用: "最近使用",
	"未找到已启用的本地模型，请刷新目录后重试。": "未找到已启用的本地模型，请刷新目录后重试。",
	"未能创建新会话，请重试。": "未能创建新会话，请重试。",
	未能完成: "未能完成",
	本机原文件: "本机原文件",
	"本机已有，待校验": "本机已有，待校验",
	本机模型: "本机模型",
	模型文件: "模型文件",
	模型文件与已有下载保留: "模型文件与已有下载保留",
	模型文件总进度: "模型文件总进度",
	模型配套已在本机: "模型配套已在本机",
	模型配套文件: "模型配套文件",
	正在下载模型: "正在下载模型",
	正在创建对话: "正在创建对话",
	正在读取设备: "正在读取设备",
	正在选择下载来源: "正在选择下载来源",
	"添加后开始新会话，不会替换其他会话的模型。": "添加后开始新会话，不会替换其他会话的模型。",
	添加并开始对话: "添加并开始对话",
	"继续使用上次的模型。不需要重新选择文件或配置。": "继续使用上次的模型。不需要重新选择文件或配置。",
	"请先创建一个项目，再开始对话。": "请先创建一个项目，再开始对话。",
	需要下载: "需要下载",
	预计下载模型文件: "预计下载模型文件",
	预计下载运行组件: "预计下载运行组件",
	下载明细: "下载明细",
	模型状态暂时无法刷新: "模型状态暂时无法刷新",
	"正在重试；此提示不代表模型已停止。": "正在重试；此提示不代表模型已停止。",
	"上次状态：运行中": "上次状态：运行中",
	模型状态待刷新: "模型状态待刷新",
	"Easy Net · 统一下载": "Easy Net · 统一下载",
	上下文未知: "上下文未知",
	"下载、导入、发现或连接模型后，即可在这里管理。": "下载、导入、发现或连接模型后，即可在这里管理。",
	下载中断: "下载中断",
	下载模型: "下载模型",
	下载状态待刷新: "下载状态待刷新",
	个已加载结果: "个已加载结果",
	为这台电脑推荐: "为这台电脑推荐",
	主文件: "主文件",
	"仅从库中移除这条记录？": "仅从库中移除这条记录？",
	仅显示模型文件: "仅显示模型文件",
	仅移除记录: "仅移除记录",
	你的模型库还是空的: "你的模型库还是空的",
	使用服务: "使用服务",
	"使用本机原文件，不重复下载或复制。": "使用本机原文件，不重复下载或复制。",
	全部来源: "全部来源",
	全部模型: "全部模型",
	"共有配套与其他模型的文件将保留。": "共有配套与其他模型的文件将保留。",
	准备中: "准备中",
	删除模型文件: "删除模型文件",
	加载更多: "加载更多",
	原位置仍有副本: "原位置仍有副本",
	"原始文件不会删除。": "原始文件不会删除。",
	原生上下文: "原生上下文",
	发现常用服务: "发现常用服务",
	发现模型: "发现模型",
	"在线搜索官方、社区与不同版本": "在线搜索官方、社区与不同版本",
	"在线目录 · 官方与社区版本": "在线目录 · 官方与社区版本",
	大小部分未知: "大小部分未知",
	导入所选: "导入所选",
	导入模型: "导入模型",
	"已移除记录；以下文件未能删除": "已移除记录；以下文件未能删除",
	以下文件已保留: "以下文件已保留",
	"已移动模型；原位置仍有副本": "已移动模型；原位置仍有副本",
	打开拖放区: "打开拖放区",
	"扫描常见模型目录，也可以选择任意文件夹。": "扫描常见模型目录，也可以选择任意文件夹。",
	扫描本机: "扫描本机",
	"找到适合你的模型，或从已有文件与服务开始。": "找到适合你的模型，或从已有文件与服务开始。",
	拖入模型文件或文件夹: "拖入模型文件或文件夹",
	"接入正在运行的推理服务，无需重新下载权重。": "接入正在运行的推理服务，无需重新下载权重。",
	搜索任意模型或仓库: "搜索任意模型或仓库",
	搜索文件: "搜索文件",
	显示所有文件: "显示所有文件",
	"未在常用端口发现服务，可输入端口进行检测。": "未在常用端口发现服务，可输入端口进行检测。",
	未找到匹配模型: "未找到匹配模型",
	未找到可导入的模型文件: "未找到可导入的模型文件",
	未配置引擎: "未配置引擎",
	本机服务: "本机服务",
	查找本机已有模型: "查找本机已有模型",
	查看分支与版本: "查看分支与版本",
	检测: "检测",
	模型库: "模型库",
	模型库状态待刷新: "模型库状态待刷新",
	模型链接: "模型链接",
	正在扫描: "正在扫描",
	正在移动: "正在移动",
	正在移动文件: "正在移动文件",
	正在获取: "正在获取",
	"正在获取版本与文件…": "正在获取版本与文件…",
	正在识别: "正在识别",
	正在读取模型库: "正在读取模型库",
	此来源暂不可用: "此来源暂不可用",
	"此模型已加入供应商，请先从供应商移除后再删除模型记录。": "此模型已加入供应商，请先从供应商移除后再删除模型记录。",
	"永久删除此模型的文件？": "永久删除此模型的文件？",
	"没有符合当前硬件及 Agent 上下文要求的已验证推荐。仍可浏览所有模型。": "没有符合当前硬件及 Agent 上下文要求的已验证推荐。仍可浏览所有模型。",
	版本: "版本",
	由运行引擎或外部服务管理: "由运行引擎或外部服务管理",
	移动失败: "移动失败",
	移动完成: "移动完成",
	移动文件: "移动文件",
	等待实际进度: "等待实际进度",
	"管理已有模型和部署配置。": "管理已有模型和部署配置。",
	管理文件: "管理文件",
	"粘贴仓库或具体文件链接，识别实际版本与文件。": "粘贴仓库或具体文件链接，识别实际版本与文件。",
	统一下载: "统一下载",
	继续: "继续",
	获取失败: "获取失败",
	获取完成: "获取完成",
	获取模型: "获取模型",
	"获取模型不会自动启动。运行兼容性由模型文件和实际引擎确认。": "获取模型不会自动启动。运行兼容性由模型文件和实际引擎确认。",
	设为主文件: "设为主文件",
	"访问此仓库可能需要平台授权。": "访问此仓库可能需要平台授权。",
	识别链接: "识别链接",
	读取任务状态: "读取任务状态",
	进入模型库: "进入模型库",
	连接所选模型: "连接所选模型",
	连接本机服务: "连接本机服务",
	选择扫描目录: "选择扫描目录",
	选择文件: "选择文件",
	选择文件夹: "选择文件夹",
	选择本机模型文件或文件夹: "选择本机模型文件或文件夹",
	通过链接获取: "通过链接获取",
	部署配置: "部署配置",
	配套文件: "配套文件",
	重新加入: "重新加入",
	链接下载: "链接下载",
	首选: "首选",
	运行上下文: "运行上下文",
	状态待刷新: "状态待刷新",
	正在加载: "正在加载",
	"请先停止当前模型，再修改部署配置。": "请先停止当前模型，再修改部署配置。",
	"推荐基于固定硬件配置。实际兼容性以启动结果为准。": "推荐基于固定硬件配置。实际兼容性以启动结果为准。",
	建议上下文: "建议上下文",
	正在执行: "正在执行",
	等待你确认: "等待你确认",
	子代理执行中: "子代理执行中",
	执行失败: "执行失败",
	最近活动: "最近活动",
	暂无消息: "暂无消息",
	正在发送: "正在发送",
	发送失败: "发送失败",
	接收结果待确认: "接收结果待确认",
	确认接收结果: "确认接收结果",
	重新编辑: "重新编辑",
	"1 个附件": "1 个附件",
	"{0} 个附件": "{0} 个附件",
	成功: "成功",
	正在工作中: "正在工作中",
	正在输入中: "正在输入中",
	空闲中: "空闲中",
	电脑离线: "电脑离线",
	delegationBoard: "任务清单",
	delegationEmpty: "暂无委派",
	delegationUnavailable: "暂时无法获取任务状态",
	delegationLoading: "正在获取任务",
	delegationRefresh: "刷新",
	delegationClose: "关闭",
	delegationMore: "加载更多",
	delegationStageComplete: "阶段完成",
	delegationOutcomePending: "待确认成果",
	delegationViewTask: "查看任务",
	delegationComplete: "已完成",
	delegationFailed: "失败",
	delegationCancelled: "已取消",
	delegationSkipped: "已跳过",
	delegationPaused: "已暂停",
	delegationWaiting: "等待确认",
	delegationQueued: "排队中",
	delegationUnconfirmed: "尚未确认",
	delegationAccepted: "已接收",
	delegationReceiptPending: "等待接收",
	delegationReceiptAccepted: "已委派",
	delegationRunning: "运行中",
	delegationBack: "返回任务清单",
	delegationOpenSession: "打开会话",
	delegationProgress: "进度",
	delegationCreated: "任务已委派",
	待办: "待办",
	sundayHistoryReset: "重置对话",
	sundayHistoryResetDetail: "之前的对话将移至历史归档，不会删除。正在委派的任务不受影响。",
	sundayHistoryResetConfirm: "归档并重置",
	sundayArchiveDelete: "删除",
	sundayArchiveRestore: "找回",
	sundayArchiveRestored: "已找回",
	sundayArchiveRestoredDetail: "摘要已作为 Markdown 加入当前上下文，现有对话不变。",
	sundayArchiveDeleteConfirm: "永久删除此归档？此操作不可撤销，现有对话不受影响。",
	sundayArchiveConfirmDelete: "确认删除",
	sundayArchiveGenerating: "正在生成摘要…",
	sundayArchiveDigest: "摘要",
	sundayArchiveSummary: "查看摘要",
	sundayArchiveOriginal: "查看原文",
	sundayHistoryArchives: "历史归档",
	sundayHistoryLoading: "正在读取…",
	sundayHistoryEarlier: "查看更多历史",
	sundayHistoryEmpty: "暂无历史记录",
	sundayHistoryBusy: "Sunday 正在工作，请等待或结束当前对话后重试。",
	sundayHistoryRetry: "重试",
	sundayHistoryUnavailable: "暂时无法读取归档",
	sundayCenterProfile: "编辑资料",
	sundayCenterActive: "进行中",
	sundayCenterInstructions: "自定义提示词",
	sundayCenterInstructionsHint: "仅对个人助理生效，不影响项目会话。下一轮使用新指令。",
	sundayCenterInstructionsPlaceholder: "例如：回复简洁，重要事项主动提醒我。"
}, Ns = {
	反馈: "回饋",
	反馈问题: "回報問題",
	复制并打开反馈页: "複製並開啟回饋頁",
	仅复制: "僅複製",
	"以下是可编辑的报错草稿。GitHub 反馈为公开内容，请检查是否包含隐私信息。不会自动提交。": "以下是可編輯的錯誤草稿。GitHub 回饋為公開內容，請檢查是否包含隱私資訊。不會自動送出。",
	反馈草稿: "回饋草稿",
	"已复制反馈草稿。": "已複製回饋草稿。",
	"已复制。请在 GitHub 粘贴并提交反馈。": "已複製。請在 GitHub 貼上並送出回饋。",
	"已复制，但未能打开反馈页。请手动打开链接。": "已複製，但未能開啟回饋頁。請手動開啟連結。",
	"复制失败，请手动选中草稿复制。": "複製失敗，請手動選取草稿複製。",
	诊断详情: "診斷詳情",
	查看诊断详情: "查看診斷詳情",
	完整诊断信息: "完整診斷資訊",
	"填写后优先使用此代理。留空时自动使用 Easy Net 已连接的代理，再尝试 Windows 手动系统代理；均未设置时直连。直连地址保持直连，网页界面仍遵循系统设置。": "填寫後優先使用此代理伺服器。留空時自動使用 Easy Net 已連線的代理伺服器，再使用 Windows 手動系統代理伺服器；均未設定時直接連線。略過代理的位址保持直接連線，網頁介面仍遵循系統設定。",
	网络代理管理: "網路代理管理",
	"Easy Net 导航": "Easy Net 導覽",
	连接由你掌控: "連線由你掌控",
	代理连接: "代理連線",
	"仅控制 Easy Net 本地代理，不会自动修改 Windows 系统代理。": "只控制 Easy Net 本機代理，不會自動修改 Windows 系統代理。",
	"切换中…": "切換中…",
	代理未就绪: "代理未就緒",
	代理连接路径: "代理連線路徑",
	暂无地址: "尚無位址",
	代理下载速度波形: "代理下載速度波形",
	"正在收集代理流量…": "正在收集代理流量…",
	"代理未连接，未采样": "代理未連線，尚未取樣",
	实时代理流量: "即時代理流量",
	公网出口位置: "公網出口位置",
	节点名称不是公网出口位置: "節點名稱不是經驗證的公網出口位置。",
	"下载（实时）": "下載（即時）",
	"上传（实时）": "上傳（即時）",
	节点选择: "節點選擇",
	按节点名称中的地区筛选: "按節點名稱中的地區篩選",
	亚洲: "亞洲",
	美洲: "美洲",
	信号: "訊號",
	路由模式: "路由模式",
	"按规则分流访问流量（推荐）": "按規則分流存取流量（建議）",
	"送入 Easy Net 的连接统一使用全局线路。": "送入 Easy Net 的連線統一使用全域線路。",
	"送入 Easy Net 的连接直接访问，不经订阅节点。": "送入 Easy Net 的連線直接存取，不經訂閱節點。",
	"开启代理后可切换路由模式。": "開啟代理後可切換路由模式。",
	订阅管理: "訂閱管理",
	我的订阅: "我的訂閱",
	"更新于 {time}": "更新於 {time}",
	本地导入的配置: "本機匯入的設定",
	还没有订阅: "還沒有訂閱",
	"正在读取节点…": "正在讀取節點…",
	"出口 IP 未检测": "出口 IP 未檢測",
	不经过订阅节点: "不經訂閱節點",
	此选中线路会阻止连接: "此選中線路會阻止連線",
	等待代理返回线路信息: "等待代理回傳線路資訊",
	开启代理后加载线路: "開啟代理後載入線路",
	"按延迟估算，第 {level} 档": "按延遲估算，第 {level} 檔",
	"测试 {node} 的延迟": "測試 {node} 的延遲",
	当前分组没有可选线路: "目前分組沒有可選線路",
	没有匹配的线路: "沒有符合的線路",
	选择最快: "選擇最快",
	未测速: "未測速",
	"测速中…": "測速中…",
	未检测: "未檢測",
	"正在读取网络状态…": "正在讀取網路狀態…",
	"未启用模型（{0}）": "未啟用模型（{0}）",
	"更新信息已刷新，请确认后重新下载。": "更新資訊已重新整理，請確認後重新下載。",
	已保存模型选择: "已儲存模型選擇",
	全局约束已保存: "全域約束已儲存",
	需要准备: "需要準備",
	此设备不支持: "此裝置不支援",
	状态不可用: "無法取得狀態",
	"没有可用的实时模型。请先在模型与供应商设置中配置。": "沒有可用的即時模型。請先在「模型與供應商」中設定。",
	"已保存的模型不可用。请选择一个可用模型。": "已儲存的模型無法使用。請選擇可用的模型。",
	打开语音设置: "開啟語音設定",
	朗读桌面字幕: "朗讀桌面字幕",
	"请不要使用控制字符，且不超过 2000 字。": "請勿使用控制字元，且不可超過 2,000 字。",
	约束有未保存的修改: "約束有未儲存的變更",
	保存约束: "儲存約束",
	语音识别模块: "語音辨識模組",
	语音播报模块: "語音播報模組",
	音色工坊依赖: "音色工坊相依套件",
	"Sunday 更新": "Sunday 更新",
	"Sunday 下载": "Sunday 下載",
	正在读取状态: "正在讀取狀態",
	待下载: "待下載",
	正在解包: "正在解壓縮",
	下载未完成: "下載未完成",
	工坊正在训练: "工坊正在訓練",
	此设备暂不支持: "此裝置暫不支援",
	未开始: "未開始",
	正在移交安装: "正在交接安裝",
	"连接暂不可用，正在重新读取": "連線暫時無法使用，正在重新讀取",
	"已下载并校验，待安装": "已下載並驗證，待安裝",
	"已知缺件 {size}，另有组件大小待确认": "已知缺少 {size}，其他元件大小待確認",
	部分组件大小待确认: "部分元件大小待確認",
	"还需下载 {size}": "還需下載 {size}",
	"当前文件 {received} / {total}": "目前檔案 {received} / {total}",
	"已接收 {received}，总量待确认": "已接收 {received}，總量待確認",
	正在停止: "正在停止",
	"下载未完成，请重试。": "下載未完成，請重試。",
	"网络中断，可重试。": "網路中斷，可重試。",
	"无法写入，请检查空间或权限。": "無法寫入，請檢查空間或權限。",
	"文件未通过校验，请重试。": "檔案未通過驗證，請重試。",
	"已有任务正在进行，请稍后重试。": "已有任務正在進行，請稍後重試。",
	正在校验安装包: "正在驗證安裝套件",
	"离开这里，下载也会继续。可在「下载」或语音设置查看进度。": "離開此處後仍會下載。可在「下載」或語音設定查看進度。",
	下载阶段未完成: "下載階段未完成",
	文件校验未完成: "檔案驗證未完成",
	解包未完成: "解壓縮未完成",
	代理: "代理",
	加速: "加速",
	互联: "互聯",
	网络检查: "網路檢查",
	"网络与 DNS": "網路與 DNS",
	连接: "連線",
	防护: "防護",
	高级与记录: "進階與記錄",
	"听得到，也看得到共享画面。": "聽得到，也看得到共享畫面。",
	"麦克风就绪，正在等待共享画面。": "麥克風就緒，正在等待共享畫面。",
	"已收到共享画面，正在准备麦克风。": "已收到共享畫面，正在準備麥克風。",
	"正在准备麦克风和共享画面。": "正在準備麥克風和共享畫面。",
	"未收到共享屏幕的第一帧，实时模式已停止。": "未收到共享螢幕的第一幀，即時模式已停止。",
	实时模式模型: "即時模式模型",
	"请在更多中选择可用的实时模型。": "請在更多中選擇可用的即時模型。",
	"所选模型下次进入生效。": "所選模型下次進入時生效。",
	"实时模式使用所选模型 {0}，会开启整屏共享和麦克风。": "即時模式使用選取的模型 {0}，會開啟整個螢幕的共享和麥克風。",
	"正在共享整屏。结束实时模式可停止共享。": "正在共享整個螢幕。結束即時模式即可停止共享。",
	"屏幕画面和识别文字会发送至 OpenCode Go；麦克风音频留在本机。": "螢幕畫面和辨識文字會傳送到 OpenCode Go；麥克風音訊留在本機。",
	"无法读取实时模式模型。": "無法讀取即時模式模型。",
	"无法保存实时模式模型。": "無法儲存即時模式模型。",
	实时模型选项: "即時模型選項",
	"使用本地 Tide": "使用本機 Tide",
	"使用 OpenCode Go 会发送所选共享画面和语音转写；麦克风音频留在本机。": "使用 OpenCode Go 會傳送所選的共享畫面和語音轉錄；麥克風音訊留在本機。",
	"使用 OpenCode Go": "使用 OpenCode Go",
	"进入后共享整个屏幕并启用麦克风。使用本地 Tide 时，实时输入输出只在本机处理。": "進入後共享整個螢幕並啟用麥克風。使用本機 Tide 時，即時輸入輸出只在本機處理。",
	语音: "語音",
	正在朗读: "正在朗讀",
	"显存不足，请释放显存后重试": "顯示記憶體不足，請釋放後再試",
	关闭本地听写: "關閉本機聽寫",
	朗读回复: "朗讀回覆",
	"本机合成，正文不上传": "本機合成，不上傳內文",
	下载并朗读: "下載並朗讀",
	正在校验语音包: "正在驗證語音包",
	正在下载语音包: "正在下載語音包",
	语音包进度: "語音包進度",
	检查语音包: "檢查語音包",
	上一句: "上一句",
	下一句: "下一句",
	朗读音色: "朗讀音色",
	朗读语气: "朗讀語氣",
	朗读速度: "朗讀速度",
	等待下一句: "等待下一句",
	正在合成语音: "正在合成語音",
	继续朗读: "繼續朗讀",
	暂停朗读: "暫停朗讀",
	停止朗读: "停止朗讀",
	此版本暂不支持本机朗读: "此版本暫不支援本機朗讀",
	这条回复没有可朗读的正文: "這則回覆沒有可朗讀的內文",
	"回复过长，暂时无法朗读": "回覆太長，暫時無法朗讀",
	"语音包下载中断，请检查网络": "語音包下載中斷，請檢查網路",
	语音包安装空间不足: "語音包安裝空間不足",
	"语音包校验失败，请重新下载": "語音包驗證失敗，請重新下載",
	未能安装语音包: "無法安裝語音包",
	"朗读中断，请重试": "朗讀中斷，請重試",
	月白: "月白",
	春禾: "春禾",
	青屿: "青嶼",
	澄川: "澄川",
	随文变调: "隨文變調",
	自然: "自然",
	轻柔: "輕柔",
	明快: "明快",
	沉稳: "沉穩",
	好奇: "好奇",
	sunday: "sunday",
	"sunday · 情感合成": "sunday · 情感合成",
	"轻量合成 · CPU": "輕量合成 · CPU",
	舒缓: "舒緩",
	常速: "常速",
	轻快: "輕快",
	"显存不足，请释放显存或改用轻量音色": "顯示記憶體不足，請釋放空間或改用輕量音色",
	后台模型: "背景模型",
	跟随聊天模型: "跟隨聊天模型",
	"后台模型不可用时，使用当前或最近的聊天模型。": "背景模型無法使用時，會使用目前或最近的聊天模型。",
	继续配置: "繼續設定",
	自定义服务: "自訂服務",
	选择预设: "選擇預設",
	"自动整理记忆，并在会话中使用。": "自動整理記憶，並在對話中使用。",
	代理偏好: "代理偏好",
	偏好: "偏好",
	"这些偏好适用于整个工作台，可随时在设置中调整。": "這些偏好適用於整個工作台，可隨時在設定中調整。",
	默认审批: "預設核准方式",
	主动记忆: "主動記憶",
	"例如：用中文回复，并在修改文件前说明计划。": "例如：用中文回覆，並在修改檔案前說明計畫。",
	直接开始: "直接開始",
	"稍后配置，直接开始": "稍後設定，直接開始",
	配置进度: "設定進度",
	连接第一个模型: "連接第一個模型",
	"正在检查并保存…": "正在檢查並儲存…",
	验证并继续: "驗證並繼續",
	"这里只检查模型列表，不发送聊天请求。服务没有模型列表时，可先保存，实际可用性以聊天为准。": "這裡只檢查模型清單，不傳送聊天請求。服務沒有模型清單時，可先儲存，再透過聊天確認是否可用。",
	会话模式: "對話模式",
	轻度: "輕度",
	中等: "中等",
	高强度: "高強度",
	完成配置: "完成設定",
	"无法打开会话：{0}": "無法開啟對話：{0}",
	新人引导: "新人引導",
	打开工作目录: "開啟工作目錄",
	发送第一条消息: "傳送第一則訊息",
	连接聊天模型: "連接聊天模型",
	选一个工作目录: "選擇工作目錄",
	"选择已有项目打开会话，也可以用其他文件夹新建项目。": "選擇既有專案開啟對話，也可以用其他資料夾建立專案。",
	"选一个文件夹作为项目。Sunday 会一起创建并打开第一个会话。": "選擇一個資料夾作為專案。Sunday 會同時建立並開啟第一個對話。",
	"输入你想做的事，或把下面的示例填入输入框。": "輸入你想做的事，或將下方的範例填入輸入框。",
	去输入: "開始輸入",
	新人引导已完成: "已完成新人引導",
	"你可以在当前会话里继续工作。": "你可以在目前的對話中繼續工作。",
	请选择模型服务: "請選擇模型服務",
	配置聊天模型: "設定聊天模型",
	"选择你已有账号的服务，或添加兼容 OpenAI 接口的服务。": "選擇你已有帳號的服務，或新增相容 OpenAI 介面的服務。",
	模型服务: "模型服務",
	服务名称: "服務名稱",
	"填写服务商提供的模型 ID": "填寫服務商提供的模型 ID",
	"获取 API Key": "取得 API Key",
	服务文档: "服務文件",
	稍后配置: "稍後設定",
	"自定义（兼容 OpenAI）": "自訂（相容 OpenAI）",
	"选择模型服务并填写 API Key": "選擇模型服務並填寫 API Key",
	"开始使用 Sunday": "開始使用 Sunday",
	"无法退出 Sunday。请完全退出应用，让安装程序继续。": "無法結束 Sunday。請完全結束應用程式，讓安裝程式繼續。",
	交互内容: "互動內容",
	"关掉卡片不会中断下载，可以继续用 Sunday；点左上角的更新图标回来看进度。": "關掉卡片不會中斷下載，可以繼續用 Sunday；點左上角的更新圖示回來看進度。",
	"安装包已下载并校验；点「立即安装」后 Sunday 会退出，装好后自动打开。": "安裝包已下載並校驗；點「立即安裝」後 Sunday 會結束，裝好後自動開啟。",
	更新已就绪: "更新已就緒",
	查看代码: "檢視程式碼",
	"交互内容运行失败，可查看代码或重试": "互動內容執行失敗，可檢視程式碼或重試",
	"交互内容过大，请缩小后重试": "互動內容過大，請縮小後重試",
	"交互内容未能加载，可查看代码或重试": "互動內容未能載入，可檢視程式碼或重試",
	成稿: "成稿",
	编辑成稿: "編輯成稿",
	说明: "說明",
	信息: "資訊",
	提示: "提示",
	注意: "注意",
	警告: "警告",
	" · 依赖保留": "· 依賴保留",
	" · 待审核 {0}": "· 待審核 {0}",
	" 个": " 個",
	" 个记录": "筆記錄",
	" 分组": "分組",
	" 子代理时间线": "子代理時間軸",
	" 时间线": "時間軸",
	" 条": " 筆",
	" 的记录": "的記錄",
	" 输入框": "輸入框",
	"# Sub-agent 委派指南\n在此编写自然语言指令，将注入到主 Agent 系统提示词中…": "# Sub-agent 委派指南 在此編寫自然語言指令，將注入到主 Agent 系統提示詞…",
	"# 全局约束\n对所有项目生效的指令。项目级 AGENTS.md 会在此基础上叠加…": "# 全域限制 對所有項目生效的指令。專案級 AGENTS.md 會在此基礎上疊加…",
	"# 输入：{0}": "# 輸入：{0}",
	"# 输出：{0}": "# 輸出：{0}",
	"# 项目级约束\n项目专属指令，会叠加在全局约束之上…": "# 專案層級限制 專案專屬指令，會疊加在全域約束之上…",
	"(项目根)": "(項目根)",
	"* 或工具名，多个用 | 分隔": "* 或工具名，多個以 | 分隔",
	"+ 添加节点": "+ 新增節點",
	"+ 添加输入": "+ 新增輸入",
	"+ 添加输出": "+ 新增輸出",
	"+ 输入端口": "+ 輸入端口",
	"+ 输出端口": "+ 輸出端口",
	"AGENTS.md · 移动端全局规则": "AGENTS.md · 行動端全域規則",
	"AGENTS.md 内容": "AGENTS.md 內容",
	"AGENTS.md 已保存": "AGENTS.md 已儲存",
	"AI 创意": "AI 創意",
	"AI 模式": "AI 模式",
	"AI（兼容）": "AI(相容)",
	"API 地址": "API 位址",
	"API 基础 URL": "API 基礎 URL",
	"API 基础 URL 必须与所选供应商一致": "API 基礎 URL 必須與所選供應商一致",
	"API 配置": "API 配置",
	"Agent 保护区域": "Agent 保護區域",
	"Agent 工具": "Agent 工具",
	"Agent 生成": "Agent 生成",
	"Agent 锁定了这段内容": "Agent 鎖定了這段內容",
	"Core App Server 连接失败": "Core App Server 連線失敗",
	"DuckDuckGo 本地代理端口": "DuckDuckGo 本地代理端口",
	"DuckDuckGo 本地代理端口（可选）": "DuckDuckGo 本機代理埠（選用）",
	"Enter 续列表 · Tab 缩进": "Enter 續列表 · Tab 縮排",
	"GPL/AGPL 组件以独立进程运行、仓库不携带代码；LamTools 仅按固定 JSON 契约调用（详见 docs/web-search-module.md）。": "GPL/AGPL 元件以獨立程序運作、倉庫不攜帶程式碼；LamTools 僅依固定 JSON 契約呼叫（詳見 docs/web-search-module.md）。",
	"HTTP 代理": "HTTP 代理",
	"ISO 时间": "ISO 時間",
	"JSON 文件与模板": "JSON 檔案與模板",
	"Linux 直接运行本机命令，不提供 Windows shell 选择。": "Linux 直接執行本機指令，不提供 Windows shell 選擇。",
	"MCP 工具名": "MCP 工具名",
	"MCP 工具名不能为空": "MCP 工具名稱不能為空",
	"Markdown 笔记工作区": "Markdown 筆記型工作區",
	"Python 脚本": "Python 腳本",
	"Python 脚本（兼容）": "Python 腳本(相容)",
	"Python 表达式": "Python 表達式",
	"RAG 不可用": "RAG 不可用",
	"SKILL.md 正文，加载后应遵循的指引": "SKILL.md 正文，載入後應遵循的指引",
	"Study 未启用": "Study 未啟用",
	"Sub Agent 思考模式": "Sub Agent 思考模式",
	"Sub Agent 模型": "Sub Agent 模型",
	"Sunday 工作区": "Sunday 工作區",
	"Sunday 设置": "Sunday 設定",
	"URL 不能为空": "URL 不能為空",
	"Web Search 引擎": "Web Search 引擎",
	"[…截断，仅显示尾部…]\n": "[…截斷，僅顯示尾部…]",
	"^子代理\\s+(.+?)\\s+({0})\\s*[：:]\\s*([\\s\\S]+)$": "^子代理\\s+(.+?)\\s+({0})\\s*[：:]\\s*([\\s\\S]+)$",
	"^子代理\\s+(.+?)\\s+({0})\\s*。?\\s*$": "^子代理\\s+(.+?)\\s+({0})\\s*。 ?\\s*$",
	"at（ISO 时间）": "at（ISO 時間）",
	"baidu（百度，国内可达）": "baidu（百度，國內可達）",
	"bing（必应中文）": "bing（必應中文）",
	"command (Shell 命令)": "command (Shell 指令)",
	"command 不能为空": "command 不能為空",
	"ddg（DuckDuckGo，海外）": "ddg（DuckDuckGo，海外）",
	"hook 失败时阻断执行": "hook 失敗時阻斷執行",
	"hooks.json 内容": "hooks.json 內容",
	"hooks.json 当前无法解析（不是合法 JSON），已取消保存。请先到「原始配置」视图修复后再添加 Hook。": "hooks.json 目前無法解析（非合法 JSON），已取消儲存。請先到「原始設定」視圖修復後再新增 Hook。",
	"http (HTTP 请求)": "http (HTTP 請求)",
	"load_context.jsonc · 移动端全局加载规则": "load_context.jsonc · 行動端全域載入規則",
	"mcp (MCP 工具)": "mcp (MCP 工具)",
	"prompt (内联提示)": "prompt (內嵌提示)",
	"websearch.jsonc 内容": "websearch.jsonc 內容",
	"y = x * 2（输入端口名当变量，给输出端口名赋值）": "y = x * 2（輸入埠名當變量，給予輸出埠名賦值）",
	"{0} {1}": "{0} {1}",
	"{0} {1} {2}": "{0} {1} {2}",
	"{0} {1} 失败{2}": "{0} {1} 失敗{2}",
	"{0} {1} 详情": "{0} {1} 詳情",
	"{0} {1}{2}": "{0} {1}{2}",
	"{0} · 文件保留": "{0} · 檔案保留",
	"{0} · 项目设置": "{0} · 專案設定",
	"{0} › {1}编辑 {2}": "{0} › {1}編輯 {2}",
	"{0} › 编辑 {1}": "{0} › 編輯 {1}",
	"{0} 个工具": "{0} 個工具",
	"{0} 个文件": "{0} 個文件",
	"{0} 个文件 · {1}": "{0} 個檔案 · {1}",
	"{0} 个进程 · {1} 个运行中": "{0} 個程序 · {1} 個運行中",
	"{0} 会话操作": "{0} 會話操作",
	"{0} 分段": "{0} 分段",
	"{0} 分钟前": "{0} 分鐘前",
	"{0} 天前": "{0} 天前",
	"{0} 学习进度 {1}%": "{0} 學習進度 {1}%",
	"{0} 小时前": "{0} 小時前",
	"{0} 开关": "{0} 開關",
	"{0} 成果操作": "{0} 成果操作",
	"{0} 文本预览": "{0} 文字預覽",
	"{0} 文档": "{0} 文檔",
	"{0} 次调用": "{0} 次調用",
	"{0} 段": "{0} 段",
	"{0} 的操作": "{0} 的操作",
	"{0} 的格式工具": "{0} 的格式工具",
	"{0} 的过程": "{0} 的過程",
	"{0} 秒": "{0} 秒",
	"{0} 至 {1}": "{0} 至 {1}",
	"{0} 行": "{0} 行",
	"{0} 详情": "{0} 詳情",
	"{0} 附件操作": "{0} 附件操作",
	"{0} 项 · 文件保留": "{0} 項 · 檔案保留",
	"{0} 项目操作": "{0} 項目操作",
	"{0}/.lam/config/subagent/settings.json": "{0}/.lam/config/subagent/settings.json",
	"{0}/{1} 在线": "{0}/{1} 在線",
	"{0}s 后重试：{1}": "{0}s 後重試：{1}",
	"{0}{1}": "{0}{1}",
	"{0}关闭 {1}": "{0}關閉 {1}",
	"{0}内容": "{0}內容",
	"{0}分": "{0}分",
	"{0}原上下文已保留": "{0}原始上下文已保留",
	"{0}向 {1} 发送消息": "{0}向 {1} 發送訊息",
	"{0}天": "{0}天",
	"{0}小时": "{0}小時",
	"{0}必须是正数": "{0}必須是正數",
	"{0}接收 {1} 的消息": "{0}接收 {1} 的訊息",
	"{0}操作": "{0}操作",
	"{0}月{1}日": "{0}月{1}日",
	"{0}标题": "{0}標題",
	"{0}说明": "{0}說明",
	"{0}运行详情": "{0}運行詳情",
	"{0}颜色节点": "{0}顏色節點",
	"{0}（{1}–{2}）": "{0}（{1}–{2}）",
	"{0}（当前配置）": "{0}（目前配置）",
	"{0}，不可点击": "{0}，不可點擊",
	"{0}，打开子代理面板": "{0}，開啟子代理程式面板",
	"· 优先级": "· 優先權",
	"· 历史": "· 歷史",
	"· 对话": "· 對話",
	"· 将自动添加模板内模型": "· 將自動新增模板內模型",
	"· 已登录": "· 已登入",
	"· 来源：": "· 資料來源：",
	"· 运行": "· 運行",
	通过: "通過",
	"。注入顺序：先全局约束（.lam/core/config/AGENTS.md），再本文件，两者相加。全局约束在「设置 → 上下文」内编辑。": "。注入順序：先全域約束（.lam/core/config/AGENTS.md），再本文件，兩者相加。全域約束在「設定 → 上下文」內編輯。",
	"「{0}」文件夹里的方案 — 点开读全文，就绪后开工。": "“{0}”資料夾裡的方案 — 點開讀全文，就緒後開工。",
	"」将被删除": "”將被刪除",
	"」将被删除，且无法恢复。": "”將被刪除，且無法恢復。",
	"」文件夹里的方案 — 点开读全文，就绪后开工。": "」資料夾裡的方案 — 點開讀全文，就緒後開工。",
	"」文件夹；写好后就出现在这里。 方案是一篇普通的 Markdown 文档，你也可以直接新建一篇来写。": "」資料夾；寫好後就出現在這裡。 方案是一本普通的 Markdown 文檔，你也可以直接新建一篇來寫。",
	"」还有没保存的内容，离开就会丢掉。": "」還有沒保存的內容，離開就會丟掉。",
	"一个 Step 是一次模型响应及其后续工具结果；默认保留 0 个 Step，历史会全部汇总；随后程序会将最新 20 条用户指令原文追加为编号的“Recent user messages”段落。令牌预算不足时较早条目会静默丢弃。": "一個 Step 是一次模型回應及其後續工具結果；預設保留 0 個 Step，歷史會全部匯總；隨後程式會將最新 20 個使用者指令原文追加為編號的「Recent user messages」段落。令牌預算不足時較早條目會靜默丟棄。",
	"一个本地优先的 Agent 工作台：管理会话、记忆与自动化任务， 你的数据与配置都留在本机。": "一個本地優先的 Agent 工作台：管理會話、記憶與自動化任務， 你的資料與設定都留在本機。",
	一句话说明这个技能的用途: "一句話說明這個技能的用途",
	一次性: "一次性",
	"一次性触发器需要 at 时间": "一次性觸發器需要 at 時間",
	上一步: "上一步",
	上一页附件: "上一頁附件",
	上下文: "上下文",
	"上下文 {0}（{1}）": "上下文 {0}（{1}）",
	"上下文、输出、Temperature 与高级适配": "上下文、輸出、Temperature 與高級適配",
	上下文占用: "情境佔用",
	上下文压缩: "情境壓縮",
	上下文已压缩: "上下文已壓縮",
	上下文窗口: "上下文視窗",
	上下文菜单: "快顯選單",
	"上传中…": "上傳中…",
	上传失败: "上傳失敗",
	"上传失败 {0} 个 — {1}": "上傳失敗 {0} 個 — {1}",
	上传文件: "上傳文件",
	"上传文件，或让助手把要留存的产出归入资料库。": "上傳文件，或請助手把要留存的產出歸入庫。",
	上移: "上移",
	"上移 {0}": "上移 {0}",
	上级目录: "上級目錄",
	上页: "上頁",
	下一个模式: "下一個模式",
	下一页附件: "下一頁附件",
	下次: "下次",
	下移: "下移",
	"下移 {0}": "下移 {0}",
	"下载 {0}%": "下載 {0}%",
	下载中: "下載中",
	"下载中…": "下載中…",
	下载安装包: "下載安裝包",
	"下载完成 100%": "下載完成 100%",
	"下载完成后点击「立即安装」。": "下載完成後點選「立即安裝」。",
	"下载完成后请先退出 Sunday，再运行安装包完成升级。": "下載完成後請先退出 Sunday，再執行安裝包完成升級。",
	下页: "下頁",
	不使用代理的地址: "不使用代理程式的地址",
	不可用: "不可用",
	不归档: "不歸檔",
	不迭代: "不迭代",
	全部星级: "全部星級",
	按最低星级筛选: "依最低星級篩選",
	不限: "不限",
	"与运行时的确认通道已断开，恢复连接后才能提交选择。": "與運行時的確認通道已斷開，恢復連線後才能提交選擇。",
	个: "個",
	"个 · 工作流 revision": "個 · 工作流程 revision",
	个产物: "個產物",
	个人: "個人",
	个文件: "個文件",
	个条目: "筆",
	个模型: "模型",
	"个模型，可来自多个供应商": "個模型，可來自多個供應商",
	个节点: "個節點",
	中: "中",
	"中止（默认）": "中止（預設）",
	中继: "中繼",
	"中继.{0}": "中繼.{0}",
	中继点: "中繼點",
	中间产物: "中間產物",
	"中（默认）": "中（預設）",
	"为 {0} 添加第一个模型": "為 {0} 新增第一個模型",
	"为不同工作模式配置模型可用的工具。": "為不同工作模式配置模型可用的工具。",
	"为供应商添加一个可调用的模型。": "為供應商增加一個可呼叫的模型。",
	主导航: "主導航",
	主界面: "主介面",
	主题: "主題",
	"主题会即时同步到当前 Sunday 界面。": "主題會即時同步到目前 Sunday 介面。",
	"主题和密度只影响当前 Sunday 界面。": "主題和密度只影響目前 Sunday 介面。",
	主题预设: "主題預設",
	"之后可在 Sunday 设置中继续添加供应商、模型或调整权限模式。": "之後可在 Sunday 設定中繼續新增供應商、模型或調整權限模式。",
	事件: "事件",
	"事件 · {0}": "事件 · {0}",
	"事件审计（": "事件審計（",
	事件类型: "事件類型",
	"事件类型，如 artifact.changed": "事件類型，如 artifact.changed",
	"事件触发器需要 event_type": "事件觸發器需要 event_type",
	于: "於",
	产品发布: "產品發布",
	产物: "產物",
	人工任务: "人工任務",
	人工任务已提交: "人工任務已提交",
	人工协作: "人工協作",
	人工审批: "人工核准",
	"仅在需要时暴露给 Agent": "僅在需要時暴露給 Agent",
	"仅展示用户、中间产物与产物三类。移除只改变成果库状态，不删除文件。": "僅展示使用者、中間產物與產物三類。移除只改變成果庫狀態，不刪除檔案。",
	"仅支持 .zip 安装包：{0}": "僅支援 .zip 安裝套件：{0}",
	仅用于建立设备信任: "僅用於建立裝置信任",
	从一个新会话开始: "從一個新會話開始",
	"从左侧文件树打开一篇笔记。": "從左側文件樹開啟一篇筆記。",
	"从左侧添加一个模型供应商，开始使用 Sunday。": "從左側新增一個模型供應商，開始使用 Sunday。",
	从当前环境导入: "從目前環境導入",
	从成果库移除: "從成果庫移除",
	"从成果库移除 (": "從成果庫移除 (",
	"从成果库移除 {0}": "從成果庫移除 {0}",
	"从成果库移除？": "從成果庫移除？",
	从收藏移除: "從收藏中移除",
	从此处另开会话: "從此處另開會話",
	从此节点运行: "從此節點運行",
	"从此节点运行…": "從此節點運行…",
	"从第 {0} 行": "從第 {0} 行",
	从设备文件中选择: "從設備檔案中選擇",
	从资料库移除: "從庫移除",
	代码: "代碼",
	代码开发: "程式碼開發",
	任务: "任務",
	"任务 {0}…": "任務 {0}…",
	"任务创建后，这里会显示每次运行的时间与结果。": "任務建立後，這裡會顯示每次運行的時間與結果。",
	任务已处理: "任務已處理",
	任务数量: "任務數量",
	任务标题: "任務標題",
	任务类型: "任務類型",
	"任务类型 {0}": "任務類型 {0}",
	"任务类型“{0}”重复，请保留一条。": "任務類型「{0}」重複，請保留一條。",
	"任务运行中，请先停止任务再分叉": "任務運作中，請先停止任務再分叉",
	"任务运行中，请先停止任务再回退": "任務運作中，請先停止任務再回退",
	"任务运行中，请先停止任务再编辑": "任務運作中，請先停止任務再編輯",
	任务页签: "任務頁籤",
	份方案: "份方案",
	优先级: "優先權",
	"优先级 {0}": "優先權 {0}",
	会参与激活: "會參與激活",
	会话: "會話",
	会话与项目: "會話與項目",
	会话已重命名: "會話已重新命名",
	会话操作: "會話操作",
	会话标题: "會話標題",
	估算: "估算",
	位置: "位置",
	低: "低",
	余烬渐变: "餘燼漸變",
	作为引导发送: "作為引導發送",
	"使用官方模板自动填充连接信息和模型。": "使用官方範本自動填入連接資訊和模型。",
	"使用选定模型生成结果。": "使用選定模型產生結果。",
	"使用默认应用打开？": "使用預設應用程式開啟？",
	"例如 C:\\certs\\root-ca.pem": "例如 C:\\certs\\root-ca.pem",
	"例如 deepseek-v4-flash": "例如 deepseek-v4-flash",
	"例如 http://127.0.0.1:7890": "例如 http://127.0.0.1:7890",
	"例如 localhost,127.0.0.1,::1,.example.com,*.corp.com": "例如 localhost,127.0.0.1,::1,.example.com,*.corp.com",
	"例如：Free": "例如：Free",
	"例如：Review 最近 24 小时的提交，总结可能引入的 bug 和修复建议": "例如：Review 最近 24 小時的提交，總結可能引入的 bug 和修復建議",
	"例如：invoice.created": "例如：invoice.created",
	"例如：quality >= 0.8": "例如：quality >= 0.8",
	"例如：代码审查": "例如：程式碼審查",
	"例如：偏好": "例如：偏好",
	"例如：导出显示进度": "例如：匯出顯示進度",
	"例如：我的供应商": "例如：我的供應商",
	"例如：手机项目": "例如：手機項目",
	"例如：每日同步": "例如：每日同步",
	"例如：用户偏好.md": "例如：用戶偏好.md",
	"例如：迭代计划": "例如：迭代計劃",
	供应商: "供應商",
	供应商列表: "供應商列表",
	供应商名称: "供應商名稱",
	供应商已删除: "供應商已刪除",
	供应商已更新: "供應商已更新",
	供应商已添加: "供應商已新增",
	供应商空状态: "供應商空狀態",
	供应商详情: "供應商詳情",
	供应商配置: "供應商配置",
	依赖: "依賴",
	依赖就绪: "依賴就緒",
	依赖未知: "依賴未知",
	依赖缺失: "依賴缺失",
	侧栏滚动条: "側欄捲軸",
	拖动调整左侧栏宽度: "拖曳調整左側欄寬度",
	便签: "便條",
	"便签.{0}": "便條.{0}",
	保存: "儲存",
	保存中: "保存中",
	"保存中…": "保存中…",
	"保存为所有项目的全局基线；项目可单独覆盖。": "儲存為所有項目的全域基準；項目可單獨覆寫。",
	保存供应商: "保存供應商",
	"保存冲突，请选择处理方式": "儲存衝突，請選擇處理方式",
	"保存冲突：远端版本已更新。请选择采用远端，或保留本地后重试。": "儲存衝突：遠端版本已更新。請選擇採用遠端，或保留本地後重試。",
	保存到: "儲存至",
	"保存到全局配置 ~/.lam/core/config/subagent/guide.md。项目级配置请在项目设置内编辑。留空保存则恢复为内置默认。CLI：core subagent guide show/set/edit --scope global": "儲存到全域設定 ~/.lam/core/config/subagent/guide.md。項目級配置請在項目設定內編輯。留空保存則恢復為內建預設。 CLI：core subagent guide show/set/edit --scope global",
	"保存到项目配置 {0}/.lam/config/subagent/guide.md。留空保存则移除项目级配置，回退到继承的全局 / 内置默认。CLI：core subagent guide show/set/edit --scope project --work-root <root>": "儲存到專案配置 {0}/.lam/config/subagent/guide.md。留空保存則移除項目級配置，回退到繼承的全域 / 內建預設。 CLI：core subagent guide show/set/edit --scope project --work-root <root>",
	"保存到项目配置 {0}/.lam/config/subagent/settings.json。": "儲存到專案配置 {0}/.lam/config/subagent/settings.json。",
	"保存后将移除当前项目覆盖，恢复继承全局策略。": "儲存後將移除目前項目覆蓋，恢復繼承全域策略。",
	"保存后新发起的模型、MCP 与命令调用立即按新设置走；已连接的 MCP 服务与已运行的后台命令需重启应用。": "儲存後新發起的模型、MCP 與指令呼叫立即按新設定走；已連線的 MCP 服務與已執行的後台指令需重新啟動應用。",
	"保存在此设备的应用私有 SQLite 配置中。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。": "保存在此裝置的應用私有 SQLite 配置中。專案級規則請在「專案設定 → 專案」內編輯，兩者會相加註入系統提示字。",
	"保存在此设备的应用私有 SQLite 配置中，全局规则叠加到本机工作区。": "儲存在此裝置的應用私有 SQLite 配置中，全域規則疊加到本機工作區。",
	"保存失败，修改仍保留在当前编辑器。": "儲存失敗，修改仍保留在目前編輯器中。",
	"保存失败：{0}": "儲存失敗：{0}",
	"保存失败：{0}。你的草稿仍保留，请核对重合区域。": "儲存失敗：{0}。你的草稿仍保留，請檢查重疊區域。",
	"保存失败：笔记已被更新，你的草稿仍保留。": "儲存失敗：筆記已更新，你的草稿仍保留。",
	保存工作流: "儲存工作流程",
	"保存工作流（有未保存修改）": "儲存工作流程（有未儲存修改）",
	保存并切换: "儲存並切換",
	保存并继续: "保存並繼續",
	保存成员: "保存會員",
	保存模型: "保存模型",
	保存触发器: "儲存觸發器",
	保存配置: "儲存配置",
	保持电脑运行: "維持電腦運作",
	工作时防止自动熄屏: "工作時防止自動熄屏",
	"任务执行或实时会话期间保持屏幕开启。工作结束后恢复系统设置，手动锁屏和熄屏不受影响。": "執行任務或即時工作階段期間保持螢幕開啟。工作結束後恢復系統設定，仍可手動鎖定或關閉螢幕。",
	"保留最近的 Step": "保留最近的 Step",
	保留本地修改并用远端版本号重试保存: "保留本地修改並以遠端版本號重試保存",
	保留本地并重试: "保留本地並重試",
	信任: "信任",
	修改于: "修改於",
	"修改后需重启后端生效。": "修改後需重新啟動後端生效。",
	"修改范围：原 {0} 行起，新 {1} 行起": "修改範圍：原 {0} 行起，新 {1} 行起",
	候选结论: "候選結論",
	值: "值",
	"停止失败：{0}": "停止失敗：{0}",
	停止工作流: "停止工作流程",
	停止运行: "停止運行",
	"停止运行（子代理仍在运行）": "停止運作（子代理仍在執行）",
	停用: "停用",
	"停用失败：{0}": "停用失敗：{0}",
	允许工作目录外: "允許工作目錄外",
	允许手机控制这台电脑: "讓手機控制這台電腦",
	允许访问工作目录以外: "允許存取工作目錄以外",
	"允许读写工作目录之外的路径。": "允許讀寫工作目錄之外的路徑。",
	先保存工作流再排队: "先保存工作流程再排隊",
	先保存工作流再运行: "先保存工作流程再運行",
	先在左侧选择一个项目: "先在左側選擇一個項目",
	"先在左侧选择一个项目 — 资料库跟随项目。": "先在左側選擇一個項目 — 庫跟隨項目。",
	"先在左侧选择一个项目 — 资料库跟随项目文件夹。": "先在左側選擇一個項目 — 庫跟隨專案資料夾。",
	"先提供背景方向，其他区域可继续单独调整。": "先提供背景方向，其他區域可繼續單獨調整。",
	"先用 read_file 读回这份方案（它在当前项目之外，读到它需要你先申请访问批准），对照仓库现状核对需求与步骤，有出入的地方先记下结论；": "先用 read_file 讀回這份方案（它在當前項目之外，讀到它需要你先申請訪問批准），對照倉庫現狀核對需求與步驟，有出入的地方先記下結論；",
	"先用 read_file 读回这份方案，对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；": "先用 read_file 讀回這份方案，對照倉庫現狀核對需求與步驟，有出入的地方先記下結論並更新方案文件；",
	先进入一个项目: "先進入一個項目",
	"先进入一个项目，再操作它的记忆": "先進入一個項目，再操作它的記憶",
	先选一个工作目录: "先選一個工作目錄",
	"克制的中性灰阶。": "克制的中性灰階。",
	"全局上下文。注入顺序：全局 AGENTS.md（优先级 5）→ 项目 AGENTS.md（10）；load_context 的 addition/except 全局叠加到每个工作区。": "全域上下文。注入順序：全域 AGENTS.md（優先權 5）→ 專案 AGENTS.md（10）；load_context 的 addition/except 全域疊加到每個工作區。",
	全局上下文加载: "全域上下文載入",
	"全局基线适用于所有项目；项目可按同名任务类型覆盖。": "全域基準適用於所有項目；項目可依同名任務類型覆寫。",
	"全局搜索：跨项目查找会话、消息与学习资料。": "全域搜尋：跨專案尋找會話、訊息與學習資料。",
	全局约束: "全域約束",
	"全局规则作为基线；这里只编辑项目覆盖，同名任务类型以项目规则为准。当前合并后 {0} 条。": "全域規則作為基準；這裡只編輯項目覆蓋，同名任務類型以項目規則為準。當前合併後 {0} 條。",
	全局记忆: "全域記憶",
	"全应用的出口流量走哪里，以及它们信任哪个根证书。": "全應用程式的出口流量走哪裡，以及它們信任哪一個根憑證。",
	全选: "全選",
	全部: "全部",
	全部删除: "全部刪除",
	全部工具: "全部工具",
	全部工具可用: "全部工具可用",
	全部状态: "全部狀態",
	全部类型: "全部類型",
	全部角色: "全部角色",
	公式: "公式",
	"六位数字码 5 分钟内有效且只能使用一次": "六位數位碼 5 分鐘內有效且只能使用一次",
	"共 {0} 个 · 已信任 {1}{2}": "共 {0} 個 · 已信任 {1}{2}",
	"共 {0} 个 · 已启用 {1}": "共 {0} 個 · 已啟用 {1}",
	关于与更新: "關於與更新",
	关系: "關係",
	关系图: "關係圖",
	关系图例: "關係圖例",
	关系图加载中: "關係圖載入中",
	关联: "關聯",
	关闭: "關閉",
	关闭并保留草稿: "關閉並保留草稿",
	"恢复默认？": "恢復預設？",
	"将清除已发布的主题与当前草稿，无法撤销。": "將清除已發佈的主題與目前草稿，無法復原。",
	"主题文件过大，请检查是否误选了其他文件": "主題檔案過大，請確認是否誤選了其他檔案",
	"关闭 Sub Agent": "關閉 Sub Agent",
	"关闭 {0} 失败": "關閉 {0} 失敗",
	"关闭了 {0}": "關閉了 {0}",
	"关闭后工具从工具集移除；启用但 API 地址为空时，调用返回“未配置生图 API”。": "關閉後工具從工具集移除；啟用但 API 位址為空時，呼叫會傳回「未配置生圖 API」。",
	关闭工作流标签: "關閉工作流程標籤",
	"关闭提示：{0}": "關閉提示：{0}",
	关闭文本预览: "關閉文字預覽",
	关闭网格吸附: "關閉網格吸附",
	关闭节点目录: "關閉節點目錄",
	"关闭设置？": "關閉設定？",
	关闭详情: "關閉詳情",
	关闭详细调整: "關閉詳細調整",
	关闭配对码: "關閉配對碼",
	关闭面板: "關閉面板",
	关闭预览: "關閉預覽",
	其他: "其他",
	其他处理方式: "其他處理方式",
	"其余时间用另一个模式；跨天时段同样有效。": "其餘時間用另一個模式；跨天時段同樣有效。",
	兼容: "相容",
	"兼容旧版 AI 节点。": "相容於舊版 AI 節點。",
	"兼容旧版 Python 脚本节点。": "相容於舊版 Python 腳本節點。",
	"兼容旧版分支节点。": "相容於舊版分支節點。",
	"兼容旧版转换节点。": "相容於舊版轉換節點。",
	内存中断自动续跑: "記憶體中斷自動續跑",
	内容宽度: "內容寬度",
	"内容（content）": "內容（content）",
	内核配置: "核心配置",
	内置: "內置",
	内置默认: "內建默認",
	"内置：": "內建：",
	写: "寫",
	"写下想法…": "寫下想法…",
	"写下注释…": "寫下註解…",
	"写点什么，助手下次就会读到它。": "寫點什麼，助手下次就會讀到它。",
	"决定工具执行前是否需要你确认。": "決定工具執行前是否需要你確認。",
	"决定模型是否接收图片，以及是否启用推理参数。": "決定模型是否接收圖片，以及是否啟用推理參數。",
	"准备开干！": "準備開乾！",
	几号: "幾號",
	出错: "出錯",
	分层: "分層",
	"分支 {0}": "分支 {0}",
	"分支（兼容）": "分支(兼容)",
	分段: "分段",
	分组: "分組",
	"分组.{0}": "分組.{0}",
	分组键: "分組鍵",
	打开项目侧栏: "開啟專案側欄",
	收起项目侧栏: "收合專案側欄",
	"当前窗口太小，无法分屏": "目前的視窗太小，無法分割畫面",
	切换侧栏: "切換側欄",
	"切换到 ": "切換到",
	"切换前要如何处理当前草稿？": "切換前要如何處理目前草稿？",
	切换右侧栏: "切換右側欄",
	切换模式: "切換模式",
	"切换模式，当前 {0}": "切換模式，目前為 {0}",
	"列出 {0}": "列出 {0}",
	列出目录: "列出目錄",
	列表视图: "清單視圖",
	刚刚: "剛剛",
	刚刚打开: "剛打開",
	创建: "創建",
	"创建 {0}": "建立 {0}",
	"创建一个模型组来整理所有供应商下的模型。": "建立一個模型組來整理所有供應商下的模型。",
	创建中: "創建中",
	"创建中…": "創建中…",
	创建了: "創建了",
	创建你的第一个文件夹: "建立你的第一個資料夾",
	创建分组来整理常用模型: "建立分組來整理常用模型",
	"创建失败：{0}": "建立失敗：{0}",
	创建定时任务: "建立定時任務",
	创建技能: "創建技能",
	创建文件: "建立文件",
	创建文件夹: "建立資料夾",
	"创建文件夹，整理资料库中的方案。": "建立資料夾，整理庫中的方案。",
	创建项目: "建立項目",
	删: "刪",
	删除: "刪除",
	"删除 ": "刪除",
	"删除 Hook？": "刪除 Hook？",
	"删除 {0}": "刪除 {0}",
	"删除 {0} 行": "刪除 {0} 行",
	"删除会话及历史？": "刪除會話及歷史？",
	"删除供应商及其模型配置？": "刪除供應商及其模型配置？",
	删除全部队列项和历史: "刪除全部佇列項目和歷史",
	删除内容: "刪除內容",
	"删除子代理 ": "刪除子代理",
	删除容器及其内容: "刪除容器及其內容",
	删除已结束历史: "刪除已結束歷史",
	删除待发送内容: "刪除待傳送內容",
	"删除技能 {0}": "刪除技能 {0}",
	"删除技能及目录？": "刪除技能及目錄？",
	删除文件夹: "刪除資料夾",
	"删除文件夹（含里面全部条目）": "刪除資料夾（含裡面全部條目）",
	删除方案: "刪除方案",
	删除标记: "刪除標記",
	"删除模型组（模型保留）？": "刪除模型組（模型保留）？",
	"删除模型配置？": "刪除模型配置？",
	删除此消息及之后内容: "刪除此訊息及之後內容",
	删除此轮及之后内容: "刪除此輪及之後內容",
	删除组: "刪除群組",
	"删除角色分配 {0}": "刪除角色分配 {0}",
	删除记忆: "刪除記憶",
	删除连线: "刪除連線",
	"删除选中元素（{0}）": "刪除選取元素（{0}）",
	删除项目: "刪除項目",
	"删除项目及会话记录？": "刪除項目及會話記錄？",
	刷新: "重新整理",
	"刷新中…": "刷新中…",
	刷新人工任务: "刷新人工任務",
	刷新成果库: "刷新成果庫",
	刷新激活状态: "刷新啟動狀態",
	刷新笔记文件树: "刷新筆記檔樹",
	刷新进程列表: "刷新進程列表",
	刷新队列: "刷新佇列",
	前置: "前置",
	剪切: "剪切",
	加入队列: "加入隊列",
	加粗: "加粗",
	"加载 {0} 失败：{1}": "載入 {0} 失敗：{1}",
	加载中: "載入中",
	"加载中...": "載入中...",
	"加载中…": "載入中…",
	"加载失败：": "載入失敗：",
	"加载失败：{0}": "載入失敗：{0}",
	加载技能: "載入技能",
	"加载技能 · {0}": "載入技能 · {0}",
	加载类型: "載入類型",
	助手回复: "助理回复",
	勾选后从成果库移除: "勾選後從成果庫移除",
	匹配器: "匹配器",
	"匹配这些主机的请求将直连，不经过 HTTP 代理；命令工具按同一份规则写入 NO_PROXY。 多个规则用英文逗号分隔。": "符合這些主機的請求將直連，不經過 HTTP 代理；命令工具依同一份規則寫入 NO_PROXY。 多個規則以英文逗號分隔。",
	单次: "單次",
	"单次 (single)": "單次 (single)",
	"单次 · {0}": "單次 · {0}",
	单步调试: "單步調試",
	"单步运行中…": "單步運行中…",
	卸载: "卸載",
	"卸载插件及目录？": "卸載插件及目錄？",
	历史: "歷史",
	"压缩保留最近 Step 数": "壓縮保留最近 Step 數",
	压缩后: "壓縮後",
	压缩未完成: "壓縮未完成",
	原上下文已保留: "原始上下文已保留",
	"原上下文已保留 · {0}": "原始上下文已保留 · {0}",
	原始配置: "原始配置",
	"原文已变化或暂未加载，无法准确定位。": "原文已變化或暫未加載，無法準確定位。",
	"原模型「{0}」已不可用，已改用「{1}」": "原始模型「{0}」已不可用，已改用「{1}」",
	去登录: "去登入",
	参数: "參數",
	双击打开: "雙擊打開",
	双击文本预览: "雙擊文字預覽",
	"发现新版本 v": "發現新版本 v",
	"发现新版本 v{0}": "發現新版本 v{0}",
	"发现新版本 v{0}，点击下载": "發現新版本 v{0}，點選下載",
	"发现新版本 v{0}，点击打开下载页": "發現新版本 v{0}，點選開啟下載頁",
	发现新版本时会在顶部显示提示条: "發現新版本時會在上方顯示提示條",
	发送: "傳送",
	取消: "取消",
	取消下载: "取消下載",
	取消任务: "取消任務",
	取消固定右侧栏: "取消固定右側欄",
	取消固定左侧栏: "取消固定左側欄",
	"取消失败：{0}": "取消失敗：{0}",
	取消收藏: "取消收藏",
	"取消收藏：{0}": "取消收藏：{0}",
	"取消暴露为 Agent 工具": "取消暴露為 Agent 工具",
	取消更新: "取消更新",
	取消置顶: "取消置頂",
	"取消运行 {0}": "取消執行 {0}",
	"取消选择 {0}": "取消選擇 {0}",
	"只属于「{0}」的记忆 — 模型在会话里读它，你在这里整理它。": "只屬於「{0}」的記憶 — 模型在會話裡讀它，你在這裡整理它。",
	"只改变背景板，聊天区、输入栏和控件保持中性。": "只改變背景板，聊天區、輸入列和控制項保持中性。",
	可用模式: "可用模式",
	可用至: "可至",
	"可选。填写 PEM 根证书路径后，模型请求以它为信任根，并以 SSL_CERT_FILE、NODE_EXTRA_CA_CERTS 等变量注入 MCP 与命令工具；留空则使用系统信任链。": "可選。填寫 PEM 根憑證路徑後，模型請求以它為信任根，並以 SSL_CERT_FILE、NODE_EXTRA_CA_CERTS 等變數注入 MCP 與命令工具；留空則使用系統信任鏈。",
	"可选：自然语言格式说明": "可選：自然語言格式說明",
	右侧工具: "右側工具",
	右侧工具栏: "右側工具列",
	合并: "合併",
	"合并多个输入，取首个有效值。": "合併多個輸入,取首個有效值。",
	"同一主题在两种模式下保持不同的明暗气质。": "同一主題在兩種模式下保持不同的明暗氣質。",
	同步项目: "同步項目",
	名称: "名稱",
	名称不能包含路径分隔符: "名稱不能包含路徑分隔符",
	"后端进程已停止响应（可能已崩溃）。请重启应用以恢复。": "後端進程已停止回應（可能已崩潰）。請重啟應用以恢復。",
	"向 Sub Agent 发送消息...": "向 Sub Agent 發送訊息...",
	"向 {0} 发送了消息": "向 {0} 發送了訊息",
	"向 {0} 发送消息失败": "向 {0} 發送訊息失敗",
	向下调整高度: "向下調整高度",
	"向供应商 API 发送的模型标识。": "傳送給供應商 API 的模型標識。",
	向右调整宽度: "向右調整寬度",
	启动时自动检查更新: "啟動時自動檢查更新",
	启用: "啟用",
	"启用 generate_image 工具": "啟用 generate_image 工具",
	启用了: "啟用了",
	"启用后 generate_image 工具才会上传工具集；未启用时调用会被拦截。": "啟用後 generate_image 工具才會上傳工具集；未啟用時呼叫會被攔截。",
	启用或关闭生图工具: "啟用或關閉生圖工具",
	"启用技能 {0}": "啟用技能 {0}",
	启用推理预算: "啟用推理預算",
	"启用插件 {0}": "啟用外掛程式 {0}",
	命中: "命中",
	命令: "命令",
	"命令 ": "指令",
	"命令 {0}": "指令 {0}",
	"命令…（curl/git/ffmpeg 等）": "指令…（curl/git/ffmpeg 等）",
	命令行: "命令列",
	命令输出: "命令輸出",
	回到子代理最新: "回到子代理最新",
	回到最新: "回到最新",
	回到最新消息: "回到最新消息",
	回到编辑: "回到編輯",
	回滚: "回滾",
	"固定 revision": "固定 revision",
	固定右侧栏: "固定右側欄",
	固定左侧栏: "固定左側欄",
	图标: "圖標",
	图标色彩: "圖示色彩",
	图片: "圖片",
	"图片加载失败：{0}": "圖片載入失敗：{0}",
	"图片暂时取不到，重试": "圖片暫時取不到，重試",
	图谱: "圖譜",
	"在 LamTools 手机端输入此数字": "在 LamTools 手機端輸入此數字",
	"在会话里让助手写下记忆，它就会出现在这里。": "在會話裡請助手寫下記憶，它就會出現在這裡。",
	"在当前能力范围内自动批准（工作目录外仍会确认）": "在目前能力範圍內自動核准(工作目錄外仍會確認)",
	在线: "在線",
	"在聊天里说出你的想法，助手会一边问一边把方案写进「": "在聊天裡說出你的想法，助手會一邊問一邊把方案寫進“",
	在里面新建文件夹: "在裡面新建資料夾",
	在里面新建记忆: "在裡面新記憶",
	处理中: "處理中",
	"处理中…": "處理中…",
	处理器类型: "處理器類型",
	处理您的日常任务: "處理您的日常任務",
	处理方式: "處理方式",
	备注: "備註",
	复位: "復位",
	复制: "複製",
	复制代码: "複製程式碼",
	复制回复: "複製回复",
	复制失败: "複製失敗",
	"复制失败：当前环境无法访问剪贴板": "複製失敗：目前環境無法存取剪貼簿",
	"复制完整 ID": "複製完整 ID",
	"复制完整会话 ID": "複製完整會話 ID",
	复制数字码: "複製數位碼",
	复制消息: "複製訊息",
	复制路径: "複製路徑",
	外观: "外觀",
	外观模式: "外觀模式",
	"外部搜索内核（subprocess / http）": "外部搜尋核心（subprocess / http）",
	多模态: "多模態",
	"多模态（支持图片）": "多模態（支援圖）",
	大纲: "大綱",
	失败: "失敗",
	"如 AGENTS.md / CONTEXT.md": "如 AGENTS.md / CONTEXT.md",
	"如 gpt-image-1 / flux 等，留空使用服务端默认": "如 gpt-image-1 / flux 等，留空使用服務端默認",
	"如 my-skill（字母/数字/._-）": "如 my-skill（字母/數字/._-）",
	"如需接入独立搜索工具（如 baidu-serp-api、SearXNG、openserp 等），在原始配置中扩展": "如需存取獨立搜尋工具（如 baidu-serp-api、SearXNG、openserp 等），在原始設定中擴展",
	"如：我的 DeepSeek": "如：我的 DeepSeek",
	委派子代理: "委派子代理",
	"委派子代理：{0}": "委派子代理人：{0}",
	子代理: "子代理",
	"子代理 (agent)": "子代理程式 (agent)",
	"子代理 {0}": "子代理 {0}",
	子代理委派策略: "子代理委派策略",
	子代理资源统计: "子代理資源統計",
	子代理运行中: "子代理程式運行中",
	"子代理运行中：{0}": "子代理程式運行中：{0}",
	子层: "子層",
	子工作流: "子工作流程",
	子文档: "子文檔",
	"字段，例如：": "字段，例如：",
	字节读取完成: "位元組讀取完成",
	学习: "學習",
	"学习、探索、温习": "學習、探索、溫習",
	学科: "學科",
	"安全网关已启动；LAN 使用 Noise 加密，公网连接通过自托管 Relay。": "安全閘道已啟動；LAN 使用 Noise 加密，公網連線透過自架 Relay。",
	安全边界: "安全邊界",
	安装: "安裝",
	"安装中…": "安裝中…",
	安装依赖: "安裝依賴",
	安装包约: "安裝包約",
	"安装完成后 Sunday 会自动重新打开。": "安裝完成後 Sunday 會自動重新開啟。",
	安装成功: "安裝成功",
	"安装成功：{0}": "安裝成功：{0}",
	安装插件: "安裝插件",
	"完全编辑、自动批准，并允许访问工作目录外": "完全編輯、自動批准，並允許存取工作目錄外",
	完全访问: "完整存取",
	完全访问已包含: "完全存取已包含",
	"完全访问模式会临时允许访问工作目录之外的路径。": "完全存取模式會暫時允許存取工作目錄以外的路徑。",
	完成: "完成",
	完整归档: "完整歸檔",
	"完整归档导出失败：{0}": "完整歸檔匯出失敗：{0}",
	"完整归档已保存：{0}": "完整歸檔已儲存：{0}",
	"完整归档正在准备中，请稍候。": "完整歸檔正在準備中，請稍候。",
	"官方发现与 Relay 必须登录": "官方發現與 Relay 必須登入",
	官方模板: "官方模板",
	定时任务: "排程任務",
	"定时任务 › {0}": "定時任務 › {0}",
	"定时任务 › 新建任务": "定時任務 › 新任務",
	"定时任务是一句交给 Agent 的长期指令：到点它会自己开工，跑完把结果留在会话里。 点右上角「创建定时任务」，或直接在聊天里说「每天九点把 XX 做一遍」。": "定時任務是一條交給 Agent 的長期指令：到點它會自己開工，跑完把結果留在會話裡。 點右上角「創建定時任務」，或直接在聊天裡說「每天九點把 XX 做一遍」。",
	定时任务模板: "定時任務模板",
	定时切换: "定時切換",
	实时: "實時",
	字幕暗底: "字幕暗底",
	"未能保存字幕暗底。": "無法儲存字幕暗底。",
	实时模式设置: "即時模式設定",
	"实时模式下一次模型请求生效，不影响普通聊天。": "即時模式下一次模型請求生效，不影響一般聊天。",
	留空使用默认行为: "留白以使用預設行為",
	"无法读取实时模式设置。": "無法讀取即時模式設定。",
	"无法保存实时模式设置。": "無法儲存即時模式設定。",
	实时预览: "即時預覽",
	实测: "實測",
	审批: "審批",
	容器内没有可选元素: "容器內沒有可選元素",
	宽松: "寬鬆",
	密码: "密碼",
	对话: "對話",
	导入: "匯入",
	"导入 JSON": "導入 JSON",
	"导入失败：{0}": "導入失敗：{0}",
	导入工作流: "導入工作流程",
	导出: "匯出",
	"导出失败（{0}）": "匯出失敗（{0}）",
	"导出失败：{0}": "匯出失敗：{0}",
	将移除此处的: "將移除此處的",
	"将丢弃：{items}。已完成的工具结果会保留，终止后不能继续。": "將丟棄：{items}。已完成的工具結果會保留，終止後不能繼續。",
	"尚未启动 Sub Agent": "尚未啟動 Sub Agent",
	"尚未生成配对码。": "尚未產生配對碼。",
	尚未登录服务器账号: "尚未登入伺服器帳號",
	尚未评估: "尚未評估",
	尚未连接: "尚未連接",
	"尚未配对手机。": "尚未配對手機。",
	尝试: "嘗試",
	就绪: "就緒",
	局域网: "區域網路",
	"局部图超过建议范围（{0} 节点 / {1} 条关系），已保持分页；当前布局在主线程分层计算。": "局部圖超過建議範圍（{0} 節點 / {1} 條關係），已保持分頁；目前佈局在主執行緒分層計算。",
	展开: "展開",
	搜索图层: "搜尋圖層",
	没有匹配的图层: "沒有符合的圖層",
	吸附: "吸附",
	辅助线: "輔助線",
	父级: "父級",
	尺寸: "尺寸",
	宽度: "寬度",
	高度: "高度",
	填充: "填滿",
	内容适配: "內容適配",
	固定值: "固定值",
	未设置: "未設定",
	最小: "最小",
	最大: "最大",
	背景透明度: "背景透明度",
	图片格式无法识别: "圖片格式無法識別",
	"SVG 不允许包含脚本": "SVG 不允許包含腳本",
	"展开 ": "展開",
	"展开 {0}": "展開 {0}",
	"展开{0}分区": "展開{0}分割區",
	展开全部会话: "展開全部會話",
	"展开另外 {0} 个会话": "展開另外 {0} 個會話",
	展开最近会话: "展開最近會話",
	展开运行详情: "展開運作詳情",
	工作业务: "工作業務",
	工作区: "工作區",
	"工作区域保持纯色，颜色只用于控件层级。": "工作區域保持純色，顏色只用於控制層級。",
	工作台: "工作台",
	"工作根目录：": "工作根目錄：",
	工作模式列表: "工作模式列表",
	工作模式详情: "工作模式詳情",
	工作流: "工作流程",
	工作流不存在: "工作流程不存在",
	工作流名称: "工作流程名稱",
	工作流对话: "工作流程對話",
	工作流有未保存修改: "工作流程有未儲存修改",
	工作流检查器: "工作流程檢查器",
	工作流画布: "工作流程畫布",
	工作流画布操作: "工作流程畫布操作",
	工作流缩略图: "工作流程縮圖",
	工作流节点操作: "工作流程節點操作",
	工作流节点目录: "工作流程節點目錄",
	工作流触发器与激活: "工作流程觸發器與激活",
	工作流资源: "工作流程資源",
	工作流运行输入: "工作流程運作輸入",
	工作流连线操作: "工作流程連線操作",
	工作流队列与历史: "工作流程佇列與歷史",
	工作环境: "工作環境",
	"工作环境：{0}": "工作環境：{0}",
	工作目录: "工作目錄",
	"工作目录外的读写与命令行访问会先征求你的确认，批准后本次执行。": "工作目錄外的讀寫與命令列存取會先徵求你的確認，批准後本次執行。",
	工作目录外访问: "工作目錄外訪問",
	"工作目录外访问设置保存失败，已回滚：{0}": "工作目錄外存取設定儲存失敗，已回溯：{0}",
	工作目录外需确认: "工作目錄外需確認",
	工具: "工具",
	"工具 {0} 不可用：请求了当前环境没有注册的工具。": "工具 {0} 不可用：請求了目前環境沒有註冊的工具。",
	工具不可用: "工具不可用",
	"工具不可用：{0}": "工具不可用：{0}",
	工具列表: "工具列表",
	工具执行前请求批准: "工具執行前請求批准",
	工具模式: "工具模式",
	工具调用: "工具調用",
	工具集: "工具集",
	左对齐: "左對齊",
	已中断: "已中斷",
	"已从此处创建分叉会话；仅复制对话历史，未复制工作区或运行时状态。": "已從此處建立分叉會話；僅複製對話歷史，未複製工作區或運行時狀態。",
	已保存: "已儲存",
	"已保存，重启后端后生效。": "已儲存，重新啟動後端後生效。",
	"已保存：{0}": "已儲存：{0}",
	"已保留本地修改，正在重试保存…": "已保留本地修改，正在重試保存…",
	已信任: "已信任",
	已修改: "已修改",
	已停用: "已停用",
	"已停用。": "已停用。",
	已停用触发器: "已停用觸發器",
	已允许: "已允許",
	已关闭: "已關閉",
	已创建任务: "已建立任務",
	"已创建：{0}": "已建立：{0}",
	"已删除此轮及之后的对话；文件与成果保持不变。": "已刪除此輪及之後的對話；文件與成果保持不變。",
	"已加入队列：{0}": "已加入佇列：{0}",
	已压缩: "已壓縮",
	"已发布 v": "已發布 v",
	已取消: "已取消",
	"已取消完整归档导出。": "已取消完整歸檔匯出。",
	已取消暴露: "已取消暴露",
	已取消队列运行: "已取消佇列運行",
	已启用: "已啟用",
	已复制: "已複製",
	"已复制 {0} 个元素": "已複製 {0} 個元素",
	"已复制完整会话 ID": "已複製完整會話 ID",
	已失联: "已失聯",
	已完成: "已完成",
	"已完成|已失败|已中断|已取消": "已完成|已失敗|已中斷|已取消",
	"已导入：{0}": "已導入：{0}",
	"已导出工作流 JSON": "已匯出工作流程 JSON",
	"已导出：{0}": "已匯出：{0}",
	已就绪: "已就緒",
	"已就绪 · 已配置密钥": "已就緒 · 已設定金鑰",
	已开启: "已開啟",
	已截断: "已截斷",
	已打开: "已開啟",
	已收藏: "已收藏",
	"已新增触发器，请填写配置后保存。": "已新增觸發器，請填寫配置後儲存。",
	"已是最新版本（v": "已是最新版本（v",
	"内部测试版，已跳过应用内更新检查（请用 update-constant.ps1 更新）": "內部測試版，已跳過應用程式內更新檢查（請用 update-constant.ps1 更新）",
	已暂停: "已暫停",
	"已暂停（单步）": "已暫停（單步）",
	已暴露: "已曝光",
	"已暴露：{0}": "已曝光：{0}",
	"已替换并激活。": "已替換並啟動。",
	已替换并激活触发器: "已取代並啟動觸發器",
	已标记: "已標記",
	"已添加 {0} 个目录": "已新增 {0} 個目錄",
	"已添加节点：{0}": "已新增節點：{0}",
	"已清理 {0} 个队列/历史项": "已清理 {0} 個佇列/歷史項",
	"已激活。": "已啟動。",
	已激活触发器: "已啟動觸發器",
	已登录: "已登入",
	已禁用: "已停用",
	已移除: "已移除",
	"已粘贴 {0} 个元素": "已貼上 {0} 個元素",
	已获取: "已獲取",
	已设为默认模型: "已設為預設模型",
	已评估但未通过: "已評估但未通過",
	"已读取：{0}": "已讀取：{0}",
	"已调用{0}个工具…": "已呼叫{0}個工具…",
	已跳过: "已跳過",
	已运行: "已運行",
	已连接: "已連接",
	已退出: "已退出",
	已选: "已選",
	已选中容器: "已選取容器",
	"已通过，掌握{0}": "已通過，掌握{0}",
	已配对移动设备: "已配對行動設備",
	已配对设备: "已配對設備",
	"已配置（留空保持原密钥）": "已設定（留空保持原金鑰）",
	已采用远端版本: "已採用遠端版本",
	"已重命名：{0}": "已重新命名：{0}",
	已锁定区域: "已鎖定區域",
	布局: "佈局",
	带输入运行: "附輸入運行",
	常量: "常數",
	常量值: "常數值",
	"并发 {0}": "並發 {0}",
	并发上限: "併發上限",
	库根: "庫根",
	应用: "應用",
	建议: "建議",
	建议模型: "建議模型",
	"建议模型 {0}": "建議模型 {0}",
	开启: "開啟",
	"开启后生成设备身份和一次性六位数字配对码。": "開啟後產生裝置身分與一次六位數配對碼。",
	开启手机控制: "開啟手機控制",
	开启网格吸附: "開啟網格吸附",
	开始: "開始",
	开始使用: "開始使用",
	"开始前需要配置一个模型供应商，让 Agent 能思考与回复。": "開始前需要設定一個模型供應商，讓 Agent 思考回應。",
	"开始时间（可选）": "開始時間（可選）",
	开始配置: "開始配置",
	开工: "開工",
	引导: "引導",
	引擎: "引擎",
	引用: "引用",
	"引用外部工作流，iterate 控制执行模式": "引用外部工作流程，iterate 控制執行模式",
	归到文件夹: "歸到資料夾",
	归属此账号的设备: "歸屬此帳號的設備",
	"当主模型为文本模型且需要理解图片/视频等附件时，能力提示词会引导主 Agent 用此模型委派 sub_agent 查看。仅显示已声明": "當主模型為文字模型且需要理解圖片/影片等附件時，能力提示字會引導主 Agent 用此模型委派 sub_agent 檢視。僅顯示已聲明",
	当前主题: "當前主題",
	当前会话: "目前會話",
	当前会话可临时切换: "目前會話可暫時切換",
	当前会话说明: "目前會話說明",
	"当前使用内置默认：{0}": "目前使用內建預設：{0}",
	当前供应商: "目前供應商",
	"当前全局基线：{0}": "目前全域基線：{0}",
	当前六位数字配对码: "目前六位數配對碼",
	当前六位配对码: "目前六位配對碼",
	"当前内核：{0}": "目前核心：{0}",
	当前显示: "目前顯示",
	"当前未配置 Relay，手机无法仅凭数字码发现这台电脑；请先配置远程中转服务。": "目前未設定 Relay，手機無法僅以數位碼發現這台電腦；請先設定遠端中轉服務。",
	"当前来源：全局配置": "目前來源：全域配置",
	"当前来源：内置默认（未配置全局 guide）": "目前來源：內建預設（未配置全域 guide）",
	"当前来源：继承全局 / 内置默认（未配置项目级 guide）": "目前來源：繼承全域 / 內建預設（未配置專案級 guide）",
	"当前来源：项目配置": "目前來源：專案配置",
	当前桌面工作环境: "目前桌面工作環境",
	当前模型组: "目前模型組",
	当前模式: "目前模式",
	当前模式由插件提供: "目前模式由外掛程式提供",
	"当前步骤：第 {0} 步，{1}，{2}": "目前步驟：第 {0} 步，{1}，{2}",
	"当前没有 checklist": "目前沒有 checklist",
	当前没有可分叉的会话: "目前沒有可分叉的會話",
	当前没有可回退的会话: "目前沒有可回退的會話",
	"当前没有可用的项目，无法打开文件": "目前沒有可用的項目，無法開啟文件",
	当前没有可编辑的会话: "目前沒有可編輯的會話",
	当前没有排队运行: "目前沒有排隊運行",
	"当前没有项目覆盖，沿用全局基线；同名任务类型新增项目规则后将由项目覆盖。当前生效 {0} 条。": "目前沒有項目覆蓋，沿用全域基線；同名任務類型新增項目規則後將由項目覆寫。當前生效 {0} 條。",
	当前版本: "目前版本",
	"当前版本与软件更新（优先读取官网更新清单，官网不可达时回退 GitHub Releases）。": "目前版本與軟體更新（優先讀取官網更新清單，官網不可達時回退 GitHub Releases）。",
	"当前环境不支持拖拽安装（请使用 Release URL 粘贴安装）": "目前環境不支援拖曳安裝（請使用 Release URL 貼上安裝）",
	当前环境不支持文件导出: "目前環境不支援文件匯出",
	当前环境不支持文件选择: "目前環境不支援文件選擇",
	当前环境不支持附件选择: "目前環境不支援附件選擇",
	"当前笔记没有保存处理，修改仍保留。": "目前筆記沒有儲存處理，修改仍保留。",
	当前组: "目前組",
	"当前继承全局有效策略：{0}": "目前繼承全域有效策略：{0}",
	当前计划: "当前计划",
	当前账号: "当前账号",
	"当前选择：{0}": "目前選擇：{0}",
	当前配对码: "当前配对码",
	当前队列: "目前隊列",
	当前项目: "目前項目",
	"当前项目没有本地覆盖。": "目前項目沒有本地覆蓋。",
	"当前项目覆盖：{0}": "目前項目覆蓋：{0}",
	"当前项目还没有可用会话。新建会话后即可开始工作。": "目前項目還沒有可用會話。新建會話後即可開始工作。",
	当前默认状态: "目前預設狀態",
	待你选择: "待你选择",
	待处理: "待處理",
	待处理项: "待处理项",
	待定: "待定",
	待审核: "待审核",
	待接入: "待接入",
	待评定: "待评定",
	待配置: "待配置",
	"待配置 · 缺少 API Key": "待設定 · 缺少 API Key",
	循环: "循環",
	"循环 (loop)": "循环 (loop)",
	必填: "必填",
	"必须与所选供应商的 API 基础 URL 一致。": "必須與所選供應商的 API 基礎 URL 一致。",
	快捷操作: "快速操作",
	快速开始: "快速開始",
	思索: "思索",
	思考: "思考",
	"思考中…": "思考中…",
	"思考了{0}s": "思考了{0}s",
	思考了一会: "思考了一會",
	思考模式: "思考模式",
	思考等级: "思考等级",
	思考等级选项: "思考等級選項",
	恢复: "恢復",
	"恢复 {0}": "還原 {0}",
	恢复到成果库: "恢復到成果庫",
	恢复默认: "還原預設值",
	"想了解什么？": "想了解什麼？",
	"想如何整理笔记…": "想如何整理筆記…",
	"想学什么…": "想學什麼…",
	成员: "成員",
	成果: "成果",
	成果列表: "成果列表",
	成果库: "成果庫",
	成果筛选: "成果篩選",
	"我想学{0}，给我讲一下": "我想學{0}，跟我講一下",
	"或粘贴 GitHub Release URL：": "或貼上 GitHub Release URL：",
	截止: "截止",
	"所选目录在工作区之外，已保留绝对路径": "所選目錄在工作區之外，已保留絕對路徑",
	手动: "手動",
	手动触发无需排程: "手動觸發無需排程",
	手动运行: "手動運行",
	"手机做方案，电脑开工：方案先存在手机上，桌面端导入后即可核对并开始执行。 自动送达（账号直传）尚未接入，先用导出／导入这一步。": "手機做方案，電腦開工：方案先存在手機上，桌面端導入後即可核對並開始執行。 自動送達（帳號直傳）尚未接入，先用匯出／匯入這一步驟。",
	手机控制: "手機",
	"手机控制命令将在桌面 Tauri 运行时启用": "手機控制指令將在桌面 Tauri 運行時啟用",
	"手机控制命令将在桌面 Tauri 运行时启用。": "手機控制指令將在桌面 Tauri 運行時啟用。",
	手机控制未能启动: "手機控制未能啟動",
	"手机提交数字码后，Relay 只解析连接元数据；真正的配对认证和会话数据仍通过 Noise 加密隧道完成。": "手機提交數位碼後，Relay 只解析連線元資料；真正的配對認證和會話資料仍透過 Noise 加密隧道完成。",
	"手机端还没有接入记忆目录：在会话里让助手用记忆工具整理，或连上桌面端在这里浏览。": "手機端還沒有接上記憶目錄：在會話裡請助手用記憶工具整理，或連上桌面端在這裡瀏覽。",
	手机配对: "手機配對",
	打开: "打開",
	"打开 ": "打開",
	"打开 {0}": "開啟 {0}",
	"打开 {0} 的项目记忆": "開啟 {0} 的項目記憶",
	"打开「{0}」失败：{1}": "開啟「{0}」失敗：{1}",
	"打开会话 {0}": "開啟會話 {0}",
	打开右侧面板: "打開右側面板",
	"打开后阻止系统进入空闲休眠（手动睡眠、合盖休眠不受影响），长任务不会被中断。": "開啟後阻止系統進入空閒休眠（手動睡眠、合蓋休眠不受影響），長任務不會中斷。",
	"打开后，模型的提问卡超过 5 分钟无人回答，会按「用户跳过」回传，本轮继续往下走。 需要你授权的审批卡不受影响，会一直等你处理。": "開啟後，模型的提問卡超過 5 分鐘無人回答，會依照「使用者跳過」回傳，本輪繼續往下走。 需要你授權的審核卡不受影響，會一直等你處理。",
	"打开完整设置（账号与设备）": "打开完整设置（账号与设备）",
	打开工作区: "開啟工作區",
	打开左侧会话栏: "打开左侧会话栏",
	"打开快捷操作，当前模式 {0}": "開啟快速操作，目前模式 {0}",
	打开文件夹: "開啟資料夾",
	"打开文件夹 {0}": "開啟資料夾 {0}",
	打开的工作流: "打开的工作流",
	"打开笔记 {0}": "開啟筆記 {0}",
	打开视窗: "打開視窗",
	打开账号与设备: "打开账号与设备",
	打开附件失败: "打开附件失败",
	"打开附件选择器失败：{0}": "開啟附件選擇器失敗：{0}",
	"打开项目 {0}": "開啟項目 {0}",
	执行: "執行",
	"执行 Python 脚本，并通过端口传递变量。": "執行 Python 腳本,並透過連接埠傳遞變數。",
	执行中: "執行中",
	执行前显示给用户的状态文字: "执行前显示给用户的状态文字",
	"执行动作？": "執行動作？",
	执行步骤: "執行步驟",
	"执行进度：{0}": "執行進度：{0}",
	扩展: "擴充",
	扩展提示: "擴充提示",
	"扩展自身的审批等级与 hard block 由各自的管理入口负责。": "擴展自身的審核等級與 hard block 由各自的管理入口負責。",
	"扫描中…": "掃描中…",
	扫描目录: "掃描目錄",
	批准: "批准",
	技能: "技能",
	"技能加载后 Agent 应遵循的完整指引……": "技能載入後 Agent 應遵循的完整指引…",
	把这份方案交给当前会话执行: "把这份方案交给当前会话执行",
	折叠: "折疊",
	"折叠 {0}": "折疊 {0}",
	"折叠{0}分区": "折疊{0}分區",
	折叠最近会话: "折叠最近会话",
	拍摄一张新照片: "拍一張新照片",
	拒绝: "拒絕",
	"拖动 {0} 模块排序": "拖曳 {0} 模組排序",
	拖动排序: "拖曳排序",
	拖动调整宽度: "拖曳調整寬度",
	拖动调整宽高: "拖曳調整寬高",
	拖动调整高度: "拖动调整高度",
	"拖拽 .zip 文件到此处安装": "拖拽 .zip 文件到此处安装",
	拖拽到这里上传: "拖曳到這裡上傳",
	指令: "指令",
	"指令…": "指令…",
	指标: "指標",
	按供应商: "按供應商",
	按供应商分类的模型: "按供应商分类的模型",
	"按修改时间（新到旧）": "按修改时间（新到旧）",
	按名称: "按名稱",
	"按工作流 input_params 传入": "依工作流程 input_params 傳入",
	"按条件选择后续分支。": "依條件選擇後續分支。",
	按清单使用工具: "依清單使用工具",
	按状态筛选: "依狀態篩選",
	按类型筛选: "依類型篩選",
	按组: "按組",
	按组分类的模型: "按組別分類的模型",
	"按组新增模型时必须填写 API 基础 URL": "依群組新增模型時必須填寫 API 基礎 URL",
	按角色筛选: "依角色篩選",
	"按计划运行任务，或在需要时随时执行。": "按計畫執行任務，或在需要時隨時執行。",
	"换个关键词再试。": "換個關鍵字再試。",
	换个关键词试试: "换个关键词试试",
	排队: "排隊",
	消息发送: "訊息傳送",
	直接引导: "直接引導",
	"Enter 发送方式": "Enter 傳送方式",
	"打开时直接按 Enter 会把消息立即交给当前回合；关闭时直接按 Enter 先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种。会话空闲时两个键都开新回合，两个键都不会改动已排队的项。": "開啟時直接按 Enter 會把訊息立即交給目前回合；關閉時直接按 Enter 先進入輸入佇列，本輪結束後按順序送出。Ctrl+Enter 永遠執行另一種。工作階段閒置時兩個鍵都開新回合，兩個鍵都不會改動已排隊的項目。",
	"Enter 直接引导": "Enter 直接引導",
	"当前：Enter 直接引导，Ctrl+Enter 排队": "目前：Enter 直接引導，Ctrl+Enter 排隊",
	"当前：Enter 排队，Ctrl+Enter 直接引导": "目前：Enter 排隊，Ctrl+Enter 直接引導",
	"会话正在运行时发送消息的去向：直接引导会把消息立即交给当前回合；排队会先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种，且两个键都不会改动已排队的项。": "工作階段執行中時訊息的去向：直接引導會立即交給目前回合；排隊會先進入輸入佇列，本輪結束後按順序送出。Ctrl+Enter 永遠執行另一種，且兩個鍵都不會改動已排隊的項目。",
	"排队项，可拖拽调整顺序": "排隊項目，可拖曳調整順序",
	拖拽调整顺序: "拖曳調整順序",
	"排队失败：{0}": "排隊失敗：{0}",
	"排除的默认上下文文件（except）": "排除的預設上下文檔案（except）",
	接口类型: "介面類型",
	无匹配结果: "沒有符合的結果",
	部署名称: "部署名稱",
	填写服务商控制台中的部署名称: "填寫服務商控制台中的部署名稱",
	需填写接口地址: "需填寫接口位址",
	请将接口地址中的占位符替换为实际值: "請將介面位址中的預留位置替換為實際值",
	请填写部署名称: "請填寫部署名稱",
	接口类型与适配参数: "介面類型與適配參數",
	"接收 {0} 消息失败": "接收 {0} 訊息失敗",
	"接收工作流输入。": "接收工作流程輸入。",
	控件: "控件",
	控制: "控制",
	"控制文件操作的默认范围；更高风险的规则仍由 Sunday 强制执行。": "控製檔案操作的預設範圍；較高風險的規則仍由 Sunday 強制執行。",
	"控制新会话的默认权限；当前任务可以在输入框中临时调整。": "控制新會話的預設權限；目前任務可以在輸入框中暫時調整。",
	"控制模型能看到哪些工具，以及工具在思索 / 执行模式下的暴露方式。": "控制模型能看到哪些工具，以及工具在思索 / 執行模式下的暴露方式。",
	"控制过程行前的常规、运行与完成图标；等待和错误仍使用状态色。": "控制流程行前的常規、運行與完成圖示；等待與錯誤仍使用狀態色。",
	推理: "推理",
	推理预算: "推理預算",
	"描述（description）": "描述（description）",
	提交: "提交",
	"提交中…": "提交中…",
	"提交数据必须是 JSON 对象": "提交資料必須是 JSON 對象",
	"提交数据必须是有效 JSON": "提交資料必須是有效 JSON",
	"提交数据（JSON）": "提交資料（JSON）",
	提示文本: "提示文本",
	提示文本不能为空: "提示文字不能為空",
	提问: "提問",
	提问自动继续: "提問自動繼續",
	插件: "外掛程式",
	"插件 = 工具 / 技能 / Hooks / MCP 的统一安装单元。内置插件可禁用、不可卸载；每个插件按平台分类（通用 / 桌面端专用 / 移动端专用），本机只列出适用的部分。": "插件 = 工具 / 技能 / Hooks / MCP 的統一安裝單元。內建插件可停用、不可卸載；每個插件按平台分類（通用 / 桌面端專用 / 行動端專用），本機只列出適用的部分。",
	"插件与 MCP": "插件與 MCP",
	"插件与 MCP 的 hard block 不能从此页解除。": "外掛程式與 MCP 的 hard block 不能從此頁解除。",
	更多插件: "更多外掛程式",
	在分屏中打开: "在分屏中開啟",
	在右侧分屏中打开: "在右側分屏中開啟",
	在下方分屏中打开: "在下方分屏中開啟",
	插件分区: "外掛程式分區",
	插件功能不可用: "外掛功能不可用",
	插件未返回有效数据: "外掛程式未回傳有效數據",
	"插件目录或 .zip 路径": "插件目錄或 .zip 路徑",
	"插值）": "內插）",
	"插入 Callout": "插入 Callout",
	"插入 Mermaid 图": "插入 Mermaid 圖",
	插入代码块: "插入程式碼區塊",
	插入公式: "插入公式",
	插入引用: "插入引用",
	插入表格: "插入表格",
	搜索: "搜尋",
	"搜索 {0}": "搜尋 {0}",
	"搜索不可用：{0}": "搜尋不可用：{0}",
	"搜索中…": "搜尋中…",
	"搜索了{0}次": "搜尋了{0}次",
	"搜索了{0}次…": "搜尋了{0}次…",
	"搜索任务、插件或文件": "搜尋任務、外掛程式或文件",
	搜索供应商: "搜尋供應商",
	搜索内容: "搜尋內容",
	"搜索名称、分类或说明": "搜尋名稱、分類或說明",
	"搜索名称、路径或来源…": "搜尋名稱、路徑或來源…",
	搜索工作区索引: "搜尋工作區索引",
	搜索工具: "搜尋工具",
	搜索成果库: "搜尋成果庫",
	"搜索插件未启用。到「插件」页启用 websearch 后可用。": "搜尋插件未啟用。到「外掛」頁啟用 websearch 後可用。",
	搜索服务响应正常: "搜尋服務回應正常",
	搜索模型: "搜尋模型",
	搜索模型组: "搜尋模型組",
	搜索模式: "搜尋模式",
	搜索结果: "搜尋結果",
	搜索节点: "搜尋節點",
	搜索范围: "搜尋範圍",
	搜索记忆: "搜尋記憶",
	搜索资料库: "搜尋庫",
	搜索项目: "搜尋項目",
	搜索项目和会话: "搜尋項目和會話",
	撤回: "撤回",
	撤销: "撤銷",
	撤销后设备立即失去访问权限: "撤銷後設備立即失去存取權限",
	"撤销（Ctrl/Cmd+Z）": "撤銷（Ctrl/Cmd+Z）",
	操作: "操作",
	操作失败: "操作失敗",
	"操作失败：{0}": "操作失敗：{0}",
	支持推理: "支持推理",
	"支持注释（JSONC），保存后即时生效。": "支援註解（JSONC），儲存後即時生效。",
	"收到了 {0} 的消息": "收到了 {0} 的訊息",
	收藏: "收藏",
	"收藏：{0}": "收藏：{0}",
	收起: "收合",
	"收起 ": "收起",
	"收起 {0}": "收起 {0}",
	收起会话: "收起會話",
	收起计划: "收起計劃",
	收起运行详情: "收起運行詳情",
	放大对话: "放大對話",
	放弃: "放棄",
	放弃修改: "放棄修改",
	"放弃未保存的修改？": "放棄未儲存的修改？",
	放弃本地修改并采用远端版本: "放棄本地修改並採用遠端版本",
	"敏感路径（如 .env、SSH 凭据）写入和编辑仍会阻断。": "敏感路徑（如 .env、SSH 憑證）寫入和編輯仍會阻斷。",
	教学示意图: "教學示意圖",
	教学配图: "教學配圖",
	数据: "數據",
	整理: "整理",
	记忆位置: "記憶位置",
	按项目浏览方案: "按專案瀏覽方案",
	方案操作: "方案操作",
	资料库分类: "資料庫分類",
	知识: "知識",
	项目资料: "專案資料",
	文件: "文件",
	"文件 {0}": "文件 {0}",
	"文件 · ": "文件 ·",
	文件名: "檔案名稱",
	"文件名（如 TEAM_RULES.md）": "檔案名稱（如 TEAM_RULES.md）",
	文件夹: "資料夾",
	文件夹名: "資料夾名",
	文件夹名称: "資料夾名稱",
	文件改动: "文件改動",
	"文件结束 · ": "文件結束 ·",
	文件缺失: "文件缺失",
	文件边界: "文件邊界",
	文本: "文本",
	文本操作: "文字操作",
	文本记录: "文字記錄",
	文本颜色: "文字顏色",
	"文本（不支持图片）": "文字（不支援圖片）",
	文档: "文檔",
	文档大纲: "文件大綱",
	文档知识: "文件知識",
	斜体: "斜體",
	新任务: "新任務",
	新会话将从这里开始: "新會談將從這裡開始",
	新会话默认: "新會話默認",
	"新供应商需要填写名称和 API Key": "新供應商需要填寫名稱和 API Key",
	新增: "新增",
	"新增 Hook": "新增 Hook",
	"新增 {0} 行": "新增 {0} 行",
	"新增一个模式后，就可以设置它能使用的工具。": "新增一個模式後，就可以設定它能使用的工具。",
	新增供应商: "新增供應商",
	新增模型: "新增模型",
	新增模式: "新增模式",
	新增第一条角色分配: "新增第一個角色分配",
	新增触发器: "新增觸發器",
	新建: "新建",
	新建任务: "新任務",
	新建会话: "新增對話",
	新建定时任务: "新建定時任務",
	新建工作流: "新建工作流程",
	新建技能: "新建技能",
	新建文件夹: "新建資料夾",
	"新建文件夹…": "新建資料夾…",
	新建方案: "新建方案",
	新建模型组: "新建模型組",
	新建节点: "新建節點",
	新建记忆: "新記憶",
	新建项目: "新增專案",
	方案: "方案",
	方案传输: "方案傳輸",
	方案名称: "方案名稱",
	"方案就绪后才能开工 — 在聊天里对助手说\"可以开工了\"，它会更新方案状态": "方案就緒後才能開工 — 在聊天裡對助手說\"可以開工了\"，它會更新方案狀態",
	方案编辑: "方案編輯",
	方案阅读: "方案閱讀",
	无依赖: "無依賴",
	无多模态模型: "無多模態模型",
	无工具: "無工具",
	无序列表: "無序列表",
	无技能: "無技能",
	"无法创建模型组 {0}": "無法建立模型群組 {0}",
	"无法打开学习会话，请重试": "無法開啟學習會話，請重試",
	"无法打开：{0}": "無法開啟：{0}",
	无法显示: "無法顯示",
	"无法更新连线：端口类型不兼容或端口不存在": "無法更新連線：連接埠類型不相容或連接埠不存在",
	"无法读取文本：{0}": "無法讀取文字：{0}",
	"无法连接服务器：{0}": "無法連接伺服器：{0}",
	"无法连接：端口类型不兼容或端口不存在": "無法連線：連接埠類型不相容或連接埠不存在",
	无钩子: "無鉤子",
	无需压缩: "無需壓縮",
	日: "日",
	日出渐变: "日出漸變",
	日历: "日曆",
	日历触发器需要时间: "日曆觸發器需要時間",
	日历频率: "日曆頻率",
	日志: "日誌",
	日期: "日期",
	时区: "時區",
	时间: "時間",
	"时间 {0}": "時間 {0}",
	映射: "映射",
	"显式替换现有激活，并固定到当前 revision": "明確替換現有激活，並固定到當前 revision",
	显示名称: "顯示名稱",
	显示已移除: "顯示已移除",
	显示更早的过程: "顯示更早的過程",
	显示模块: "顯示模組",
	晨会摘要: "晨會摘要",
	晨宵: "晨宵",
	智能: "智能",
	智能体: "智慧代理",
	"智能体目标…": "智能體目標…",
	"暂不可用：{0}": "暫不可用：{0}",
	暂停: "暫停",
	"暂停工作流，等待人工批准或拒绝。": "暫停工作流程,等待手動批准或拒絕。",
	暂无: "暫無",
	暂无上下文: "尚無上下文",
	暂无上下文统计: "暫無上下文統計",
	暂无会话: "暫無會話",
	"暂无内容，创建一个开始。": "暫無內容，創造一個開始。",
	"暂无可显示的 Sub Agent 事件。": "暫無可顯示的 Sub Agent 事件。",
	暂无可添加的模型: "暫無可添加的模型",
	暂无可用工具: "暫無可用工具",
	暂无可用数据: "暫無可用數據",
	暂无可用模型: "暫無可用模型",
	"暂无可用模型，可手动输入模型 ID": "暫無可用模型，可手動輸入模型 ID",
	暂无已登记项目: "暫無已登記項目",
	"暂无已登记项目。": "暫無已登記項目。",
	"暂无已移除的成果。": "暫無已移除的成果。",
	暂无待处理任务: "暫無待處理任務",
	"暂无消息，发送一个任务。": "暫無訊息，發送一個任務。",
	"暂无笔记关系。": "暫無筆記關係。",
	"暂无符合筛选条件的成果。": "暫無符合篩選條件的成果。",
	暂无节点: "暫無節點",
	"暂无触发器。新增后可配置手动或定时入口。": "暫無觸發器。新增後可設定手動或定時入口。",
	"暂无资源统计。": "暫無資源統計。",
	"暴露为 Agent 工具": "暴露為 Agent 工具",
	更新: "更新",
	"更新 v{0} 已下载并校验，点击安装": "更新 v{0} 已下載並校驗，點選安裝",
	更新于: "更新於",
	更新任务清单: "更新任務清單",
	更新定时任务失败: "更新定時任務失敗",
	"更新模型标识、能力和运行参数。": "更新模型標識、能力和運行參數。",
	更新计划: "更新計劃",
	"更新连接信息，已有密钥不会被覆盖。": "更新連線訊息，已有金鑰不會被覆蓋。",
	替换并激活: "替換並啟動",
	最低思考强度: "最低思考強度",
	"最低思考强度 {0}": "最低思考強度 {0}",
	最后一个: "最後一個",
	最多运行次数: "最多運行次數",
	最大化: "最大化",
	最大并发: "最大併發",
	最大输出: "最大輸出",
	最大运行次数: "最大運行次數",
	"最大运行次数（可选）": "最大運行次數（可選）",
	最大迭代: "最大迭代",
	最小化: "最小化",
	"最小间隔（秒）": "最小間隔（秒）",
	最新版本: "最新版本",
	最近: "最近",
	"最近一次 {0}": "最近一次 {0}",
	最近任务: "最近任务",
	最近打开: "最近打開",
	最近项目: "近期項目",
	最高思考强度: "最高思考強度",
	"最高思考强度 {0}": "最高思考強度 {0}",
	有序列表: "有序列表",
	有效期至: "有效期限至",
	有新版本可用: "有新版本可用",
	有未保存修改: "有未儲存修改",
	有未保存的修改: "有未儲存的修改",
	服务器: "伺服器",
	"服务器地址必须使用 HTTP 或 HTTPS": "伺服器位址必須使用 HTTP 或 HTTPS",
	服务器地址格式无效: "伺服器位址格式無效",
	"服务器未返回有效的桌面 Node": "伺服器未傳回有效的桌面 Node",
	"服务器请求失败（{0}）": "伺服器請求失敗（{0}）",
	服务器账号: "伺服器帳號",
	服务器返回了无效的登录凭据: "伺服器傳回了無效的登入憑證",
	服务地址: "服務地址",
	未上报: "未上報",
	未上报缓存: "未上報緩存",
	未保存: "未保存",
	未关联供应商: "未關聯供應商",
	未分组: "未分組",
	"未发现任何 Hook。点击「新增 Hook」创建事件钩子，或切换到「原始配置」手写 JSON。": "未發現任何 Hook。點選「新增 Hook」建立事件鉤子，或切換到「原始設定」手寫 JSON。",
	"未发现任何 Skill。点击「新建技能」创建，或将 SKILL.md 放入技能目录（桌面端为": "未發現任何 Skill。點選「新技能」創建，或將 SKILL.md 放入技能目錄（桌面端為",
	未发现新目录: "未發現新目錄",
	未启用: "未啟用",
	未命中: "未命中",
	未命名定时任务: "未命名定時任務",
	未命名工作流: "未命名工作流程",
	未命名来源: "未命名來源",
	未命名节点: "未命名節點",
	未命名运行: "未命名運行",
	未命名项目: "未命名項目",
	"未安装 RAG 插件；可尝试兼容搜索": "未安装 RAG 插件；可尝试兼容搜索",
	未找到匹配的项目或会话: "未找到符合的項目或會話",
	"未找到对应笔记，无法导航。": "找不到對應筆記，無法導航。",
	"未找到该消息（可能已被删除或属于子会话）": "未找到该消息（可能已被删除或属于子会话）",
	"未找到：{0}": "未找到：{0}",
	未指定: "未指定",
	未提供命令: "未提供指令",
	"未提取到正文摘要。": "未擷取至正文摘要。",
	未检查: "未檢查",
	未激活: "未激活",
	未登录: "未登入",
	未知: "未知",
	未知命令: "未知命令",
	未知触发方式: "未知觸發方式",
	未获取: "未獲取",
	"未获得收益 · ": "未獲得收益 ·",
	"未记录任务内容。": "未記錄任務內容。",
	未设置事件: "未設定事件",
	未设置时间: "未設定時間",
	"未设置（可在设置中调整）": "未設定（可在設定中調整）",
	未运行: "未運行",
	未连接到搜索服务: "未連線至搜尋服務",
	未选择: "未選擇",
	未配置: "未配置",
	"未配置（使用内置兜底：{0}）": "未配置（使用內建兜底：{0}）",
	"未回答的子代理提问 {count} 个": "未回答的子代理提問 {count} 個",
	未完成的步骤: "未完成的步驟",
	"本地 zip 路径": "本機 zip 路徑",
	本地目录: "本地目錄",
	本机: "本機",
	"本机命令工具使用的 shell": "本機指令工具使用的 shell",
	本机身份: "本機身份",
	本轮产出: "本輪產出",
	"机器内存不足导致本轮中断时，Sunday 会说明原因，并写明「可用内存大于多少就自动继续」； 内存回来后在同一会话自动开新一轮接着做，最多连续 3 次。你自己先发了新消息时不再自动继续。": "機器記憶體不足導致本輪中斷時，Sunday 會說明原因，並寫明「可用記憶體大於多少就自動繼續」； 記憶體回來後在同一會話自動開新一輪接著做，最多連續 3 次。你自己先發了新訊息時不再自動繼續。",
	权限: "權限",
	"权限偏好保存失败：{0}": "權限偏好儲存失敗：{0}",
	权限审批: "權限審批",
	"权限审批与输入框保持一致；工具清单由“工具模式”管理。": "權限核准與輸入框保持一致；工具清單由「工具模式」管理。",
	权限审批选项: "權限審批選項",
	"权限模式保存失败，已回滚：{0}": "權限模式儲存失敗，已回溯：{0}",
	条件: "條件",
	条关系: "條關係",
	条用户指令: "條使用者指令",
	来源: "來源",
	来自子代理: "來自子代理",
	松开以安装: "鬆開以安裝",
	松开鼠标上传附件: "放開滑鼠上傳附件",
	极光渐变: "極光漸變",
	极高: "極高",
	构建稳定的工作流程: "建構穩定的工作流程",
	查看: "查看",
	"查看 git 差异": "看 git 差異",
	"查看 git 状态": "查看 git 狀態",
	查看全文: "看全文",
	"查看其余 ": "看其餘",
	"查看其余 {0} 步": "看其餘 {0} 步",
	查看发布说明: "查看發布說明",
	查看官方文档: "查看官方文檔",
	标准: "標準",
	标准输出: "標準輸出",
	标记: "標記",
	标题: "標題",
	"标题（name）": "標題（name）",
	框架: "框架",
	"框架.{0}": "框架.{0}",
	桌面端专用: "桌面端專用",
	"档位 全局档": "檔位 全域檔",
	"档位 项目档": "檔位 項目檔",
	"检查中…": "檢查中…",
	"检查失败：": "檢查失敗：",
	检查更新: "檢查更新",
	"检查最近 24 小时的代码与数据变更，识别运行错误、数据丢失与权限越界等风险，并附代码位置与修复建议。": "檢查最近 24 小時的代碼與資料變更，識別運行錯誤、資料遺失與權限越界等風險，並附代碼位置與修復建議。",
	检查连接: "檢查連接",
	"检测到版本冲突，但无法读取远端版本：{0}": "偵測到版本衝突，但無法讀取遠端版本：{0}",
	"检测到版本冲突，远端版本暂不可读取": "偵測到版本衝突，遠端版本暫不可讀取",
	森林渐变: "森林漸變",
	棱镜渐变: "棱鏡漸變",
	模型: "模型",
	"模型 ID": "模型 ID",
	"模型、MCP、命令工具、网页抓取与搜索、插件安装、软件更新下载的出口流量都将经此代理； 应用界面内的网页（渲染层）跟随系统代理设置。留空时这些流量直连，不读取系统环境变量。 本机地址（localhost、127.0.0.1、::1）始终直连。": "模型、MCP、命令工具、網頁抓取與搜尋、插件安裝、軟體更新下載的出口流量都將經過此代理； 應用程式介面內的網頁（渲染層）跟隨系統代理程式設定。留空時這些流量直連，不讀取系統環境變數。 本機位址（localhost、127.0.0.1、::1）始終直連。",
	模型与供应商: "模型",
	"模型与供应商、外观主题、工具权限等应用配置。": "模型、外觀主題、工具權限等應用程式配置。",
	模型与思考参数: "模型與思考參數",
	"模型与思考强度：{0} {1}": "模型與思考強度：{0} {1}",
	模型分类方式: "模型分類方式",
	"模型分类方式保存失败，已回滚：{0}": "模型分類方式儲存失敗，已回溯：{0}",
	"模型列表加载失败，可手动输入": "模型清單載入失敗，可手動輸入",
	"模型可同时存在于多个组；删除组不会删除模型。": "模型可同時存在於多個組；刪除組不會刪除模型。",
	模型已创建并加入分组: "模型已建立並加入分組",
	模型已删除: "模型已刪除",
	模型已更新: "模型已更新",
	模型已添加: "模型已新增",
	"模型指令…": "模型指令…",
	模型数量: "模型數量",
	模型组: "模型組",
	模型组列表: "模型組列表",
	模型组已创建: "模型組已建立",
	模型组已删除: "模型組已刪除",
	模型组已更新: "模型組已更新",
	模型组成员: "模型組成員",
	模型组成员已更新: "模型組成員已更新",
	模型组空状态: "模型組空狀態",
	模型组详情: "模型組詳情",
	模型能力: "模型能力",
	模型选项: "模型選項",
	模型配置: "模型配置",
	模式: "模式",
	模式名: "模式名",
	"模式名不能为空，已取消保存": "模式名稱不能為空，已取消儲存",
	"模式名重复：{0}，已取消保存": "模式名稱重複：{0}，已取消儲存",
	模式说明: "模式說明",
	模板: "範本",
	模板入口: "範本入口",
	横向分布: "橫向分佈",
	横向滚动表格: "橫向捲動表格",
	橙色: "橘色",
	次: "次",
	次数: "次數",
	"次调用 ·": "次調用 ·",
	"欢迎使用 Sunday": "歡迎使用 Sunday",
	正在: "正在",
	"正在下载 v{0}…": "正在下載 v{0}…",
	"正在下载…": "正在下載…",
	正在下载更新: "正在下載更新",
	"正在保存…": "正在保存…",
	"正在保存项目更改…": "正在儲存項目變更…",
	"正在停止…": "正在停止…",
	"正在准备完整归档，请稍候…": "正在準備完整歸檔，請稍候…",
	"正在创建…": "正在創建中…",
	正在刷新进程列表: "正在刷新進程列表",
	"正在加载…": "正在載入…",
	正在加载历史消息: "正在載入歷史消息",
	"正在加载工具模式…": "正在載入工具模式…",
	"正在加载成果库…": "正在載入成果庫…",
	正在加载更早消息: "正在載入更早訊息",
	"正在加载笔记…": "正在載入筆記…",
	正在压缩上下文: "正在壓縮上下文",
	正在同步: "正在同步",
	"正在回答…": "正在回答…",
	正在处理: "正在處理",
	"正在安装…": "正在安裝…",
	正在安装更新: "正在安裝更新",
	"正在打开…": "正在開啟…",
	"正在检查…": "正在檢查中…",
	"正在生成配对码…": "正在產生配對碼…",
	"正在读取 Sub Agent 记录...": "正在讀取 Sub Agent 記錄...",
	"正在读取…": "正在讀取…",
	"正在读取后台进程…": "正在讀取後台程序…",
	"正在读取定时任务…": "正在讀取定時任務…",
	"正在读取文本…": "正在讀取文字…",
	"正在读取记忆…": "正在讀取記憶…",
	"正在读取资料库…": "正在讀取庫…",
	"正在读取项目…": "正在讀取項目…",
	正在输出: "正在輸出",
	正常: "正常",
	正文: "正文",
	"正在运行或已暂停的子代理 {count} 个": "正在執行或已暫停的子代理 {count} 個",
	此容器: "此容器",
	"此操作不可撤销，将": "此操作不可撤銷，將",
	"此文件将交给系统默认应用处理。": "此檔案將交給系統預設應用處理。",
	此模块暂不可用: "此模組暫不可用",
	此模块未启用: "此模組未啟用",
	此电脑: "此電腦",
	此节点: "此節點",
	此节点暂不支持可视化配置: "此節點暫不支援視覺化配置",
	步: "步",
	步骤: "步驟",
	"步：": "步：",
	每: "每",
	"每 {0} 秒": "每 {0} 秒",
	每天: "每天",
	"每天 {0}": "每天 {0}",
	每月: "每月",
	"每月 {0} 日 {1}": "每月 {0} 日 {1}",
	"每月日期必须是 1 到 31": "每月日期必須是 1 到 31",
	每月第几天: "每月第幾天",
	每次新建: "每次新建",
	已创建任务的项目与固定会话不可更换: "已建立任務的專案與固定工作階段無法更換",
	"原固定会话未确认，可保留绑定或改为每次新建": "未能確認原固定工作階段，可保留原綁定或改為每次新建",
	"处理失败，可移除后重新添加": "處理失敗，可移除後重新新增",
	每行一个: "每行一個",
	"每隔（秒）": "每隔（秒）",
	水平居中: "水平居中",
	"汇总昨天以来的会话进展、完成事项与待跟进项，生成不超过 6 条的口述摘要。只读分析，不改动文件。": "總結昨天以來的會談進展、完成事項與待跟進項，產生不超過 6 條的口述摘要。只讀分析，不改動文件。",
	汇聚: "匯集",
	"汇聚具名输入并收集为对象。": "匯聚具名輸入並收集為物件。",
	"没有匹配「{0}」的结果 — 换个关键词，或切到「全部」看看其他范围": "沒有符合「{0}」的結果 — 換個關鍵字，或切到「全部」看看其他範圍",
	没有匹配的供应商: "沒有配對的供應商",
	没有匹配的文件: "沒有符合的檔案",
	没有匹配的模型: "沒有相符的模型",
	没有匹配的模型组: "沒有相符的模型組",
	没有匹配的模式: "沒有匹配的模式",
	没有匹配的节点: "沒有符合的節點",
	没有匹配的项目: "沒有相符的項目",
	没有匹配结果: "沒有配對結果",
	没有可切换的插件模式: "沒有可切換的插件模式",
	没有找到匹配的工具: "沒有找到匹配的工具",
	没有正在登记的后台进程: "沒有正在登記的後台進程",
	没有长期后台进程: "沒有長期後台進程",
	"注入优先级（越小越靠前）": "注入優先權（越小越靠前）",
	注入到上下文的提示文本: "注入到上下文的提示文本",
	注册: "註冊",
	注释: "註釋",
	"注释.{0}": "注释.{0}",
	浅色: "淺色",
	浅色从: "淺色從",
	"浅色使用象牙白承载石墨标记，暗色反转为石墨底与象牙标记。": "淺色使用象牙白承載石墨標記，暗色反轉為石墨底與象牙標記。",
	"浅色使用雾蓝到奶油白，暗色使用墨绿到蓝黑背景，其他界面层保持中性。": "淺色使用霧藍到奶油白，暗色使用墨綠到藍黑背景，其他介面層保持中性。",
	浅色开始时间: "淺色開始時間",
	测试: "測試",
	测试失败: "測試失敗",
	测试超时: "測試逾時",
	测试通过: "測試通過",
	浏览: "瀏覽",
	"浏览…": "瀏覽…",
	"浏览了{0}个目录": "瀏覽了{0}個目錄",
	"浏览了{0}个目录…": "瀏覽了{0}個目錄…",
	浮梦: "浮夢",
	海洋渐变: "海洋漸變",
	消息附件: "訊息附件",
	淡灰: "淡灰",
	深色: "深色",
	深色从: "深色從",
	深色开始时间: "深色開始時間",
	添加: "新增",
	"添加一个 OpenAI Compatible 或其他模型供应商": "增加一個 OpenAI Compatible 或其他模式供應商",
	添加一条简短说明: "新增一則簡短說明",
	添加供应商: "新增供應商",
	添加到: "加入",
	添加到当前会话: "新增到目前會話",
	添加到收藏: "加入收藏",
	添加到文件夹: "新增到資料夾",
	添加已有模型: "新增已有模型",
	添加模型: "新增模型",
	"添加现有模型，或创建一个新模型": "新增現有模型，或建立一個新模型",
	"添加节点…": "新增節點…",
	"添加节点：{0}": "新增節點：{0}",
	添加计划: "新增計劃",
	添加附件: "新增附件",
	清单: "清單",
	清理历史: "清理歷史",
	"清理失败：{0}": "清理失敗：{0}",
	清空全部: "清空全部",
	清除: "清除",
	"清除“全部工具”后，可以单独选择需要开放的工具。": "清除「全部工具」後，可單獨選擇需要開放的工具。",
	清除搜索: "清除搜尋",
	清除节点目录搜索: "清除節點目錄搜尋",
	渐变角度: "漸層角度",
	温度: "溫度",
	激活: "激活",
	"激活会固定当前工作流 revision": "啟動會固定目前工作流程 revision",
	"激活失败：{0}": "啟動失敗：{0}",
	"激活状态刷新失败：{0}": "啟動狀態刷新失敗：{0}",
	"灰线：未上报缓存": "灰線：未上報緩存",
	灰色区压缩: "灰色區壓縮",
	灵感构思: "靈感構思",
	"点击“生成配对码”开始配对。": "點選「產生配對碼」開始配對。",
	"点击选项直接提交；也可以写下你的处理方式，回车或点「发送」。": "點擊選項直接提交；也可以寫下你的處理方式，回車或點「發送」。",
	"点此申请 API key": "點此申請 API key",
	"然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。": "然後按下 execute-plan 的流程把目標與步驟裝進目前會話的清單，再逐步開工。",
	"然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工；方案文件的更新写回它原来的位置。": "然後按下 execute-plan 的流程把目標與步驟裝進目前會話的清單，再逐步開工；方案檔案的更新寫回它原來的位置。",
	版本不符: "版本不符",
	版本信息: "版本信息",
	"版本；切换后立即生效。": "版本；切換後立即生效。",
	状态: "狀態",
	"状态消息 (可选)": "狀態訊息 (可選)",
	"状态：{0}": "状态：{0}",
	生图: "生圖",
	"生成 {0}": "生成 {0}",
	生成中: "生成中",
	生成图片: "生成圖片",
	生成工具输入: "產生工具輸入",
	生成配对码: "產生配對碼",
	"用 LamTools 手机端查看会话、继续任务并处理审批。Core 仍只监听本机地址。": "用 LamTools 手機端查看會話、繼續任務並處理審核。 Core 仍只監聽本機位址。",
	用一句话说明要怎么处理: "用一句話說明要怎麼處理",
	"用于侧边栏中的项目辨识。": "用於側邊欄的項目辨識。",
	用户: "用戶",
	用户上传: "使用者上傳",
	用户名: "使用者名",
	用户指令导航: "使用者指令導航",
	用户消息: "使用者訊息",
	电脑: "電腦",
	画布元素: "畫布元素",
	画布元素操作: "畫布元素操作",
	画布布局工具: "畫布佈局工具",
	界面: "介面",
	界面密度: "界面密度",
	界面语言: "介面語言",
	留空不限: "留空不限",
	留空以保留现有密钥: "留空以保留現有金鑰",
	留空时使用目录名称: "留空時使用目錄名稱",
	"留空时直连；填写后使用 http://127.0.0.1:端口。": "留空時直連；填寫後使用 http://127.0.0.1:埠。",
	登录: "登入",
	"登录 / 账号": "登入 / 帳號",
	"登录后在手机上配对，这里会列出已配对的设备。": "登入後在手機上配對，這裡會列出已配對的裝置。",
	"登录状态与已配对的设备。": "登入狀態與已配對的裝置。",
	的: "的",
	"的模型。": "的模型。",
	"目录 ": "目錄",
	"目录名 + frontmatter name": "目錄名 + frontmatter name",
	"目录路径（工作区相对或绝对）": "目錄路徑（工作區相對或絕對）",
	目标: "目標",
	目标与待发送输入: "目標與待發送輸入",
	相关设置: "相關設置",
	相册: "相冊",
	相机: "相機",
	知识关系: "知識關係",
	知识图谱: "知識圖譜",
	知识层级: "知識層級",
	知道了: "知道了",
	"确定删除“{0}”及其内部 {1} 个元素？此操作不可撤销。": "確定刪除「{0}」及其內部 {1} 個元素？此操作不可撤銷。",
	确认: "確認",
	确认删除: "確認刪除",
	确认放弃修改: "確認放棄修改",
	确认清理: "確認清理",
	确认清理队列: "確認清理隊列",
	确认移除: "確認移除",
	"确认（{0}秒）": "確認（{0}秒）",
	禁止: "禁止",
	"禁用技能 {0}": "禁用技能 {0}",
	"禁用插件 {0}": "停用外掛程式 {0}",
	离线: "離線",
	秒: "秒",
	移出组: "移出組",
	移动: "移動",
	移动端专用: "行動端專用",
	移动端快捷操作: "行動端快速操作",
	移动设备: "行動裝置",
	移除: "移除",
	"移除 {0}": "移除 {0}",
	移除计划: "移除計劃",
	移除记录: "移除記錄",
	"移除进程 ": "移除進程",
	"空值表示无条件；表达式不满足时，下游会跳过。": "空值表示無條件；表達式不滿足時，下游會跳過。",
	空闲: "閒置",
	"窗口（秒）": "視窗（秒）",
	立即安装: "立即安裝",
	端口: "端口",
	笔记: "筆記",
	笔记关系图: "筆記關係圖",
	笔记关联: "筆記關聯",
	笔记助手: "筆記助手",
	笔记库: "筆記庫",
	笔记总体关系图: "筆記總體關係圖",
	笔记文件树: "筆記文件樹",
	笔记来源: "筆記來源",
	笔记节点: "筆記節點",
	第: "第",
	"第 {0} / {1} 项": "第 {0} / {1} 項",
	"第 {0} 条用户指令，共 {1} 条": "第 {0} 條使用者指令，共 {1} 條",
	"第 {0} 条角色分配必须选择建议模型。": "第 {0} 條角色指派必須選擇建議模型。",
	"第 {0} 条角色分配的任务类型不能为空。": "第 {0} 條角色所指派的任務類型不能為空。",
	"第 {0} 条角色分配的最低思考强度不能高于最高思考强度。": "第 {0} 條角色分配的最低思考強度不能高於最高思考強度。",
	"第 {0} 行": "第 {0} 行",
	"第 {0}/{1} 段": "第 {0}/{1} 段",
	等待: "等待",
	等待中: "等待中",
	等待事件: "等待事件",
	等待你的选择: "等待你的選擇",
	"等待外部事件后继续执行。": "等待外部事件後繼續執行。",
	等待选择: "等待選擇",
	等待回答: "等待回答",
	策略: "策略",
	"策略作用于工作流运行；被限制的运行会进入可重试暂停态，不占用执行槽。": "策略作用於工作流程運作；被限制的運作會進入可重試暫停態，不佔用執行槽。",
	筛选资料: "篩選資料",
	筛选资料库: "篩選庫",
	"管理 web_search 工具使用的搜索引擎内核与网络代理，保存到 websearch 插件配置后即时生效。": "管理 web_search 工具使用的搜尋引擎核心與網路代理，儲存到 websearch 外掛程式配置後即時生效。",
	"管理事件钩子。未信任的 Hook 不会执行，需在此审核后启用。": "管理事件鉤子。未信任的 Hook 不會執行，需在此審核後啟用。",
	管理你的知识: "管理你的知識",
	管理定时任务: "管理定時任務",
	"管理已发现的 Skills，禁用后不会出现在斜杠命令中；新建技能写入用户级技能目录，Agent 按需 load_skill 调取。": "管理已發現的 Skills，停用後不會出現在斜線指令中；新建技能寫入使用者級技能目錄，Agent 隨選 load_skill 調取。",
	"管理已安装的插件，开关它们带来的界面与工具。": "管理已安裝的插件，開關它們帶來的介面與工具。",
	"管理模型接入、供应商配置与默认模型选择。": "管理模型存取、供應商配置與預設模型選擇。",
	管理目标: "管理目標",
	类型: "類型",
	"类型 {0}": "類型 {0}",
	粉色: "粉紅色",
	粘贴: "貼上",
	"粘贴失败：当前环境无法读取剪贴板": "貼上失敗：目前環境無法讀取剪貼簿",
	系统: "系統",
	系统打开: "系統打開",
	"系统提示词…": "系統提示詞…",
	索引可用: "索引可用",
	索引异常: "索引異常",
	索引未检查: "索引未檢查",
	紧凑: "緊湊",
	紫色: "紫色",
	紫蓝渐变: "紫藍漸變",
	红色: "紅色",
	纯文本: "純文本",
	"纯色层级更安静，并以清晰实线边界维持长期工作的可读性。": "純色層級較安靜，並以清晰實線邊界維持長期工作的可讀性。",
	纵向分布: "縱向分佈",
	终止进程: "終止進程",
	"终止进程 ": "終止進程",
	"终止这个回合？": "終止這個回合？",
	结束: "結束",
	结果: "結果",
	"结果上限 limit（默认 5，1-20）": "結果上限 limit（預設 5，1-20）",
	结论: "結論",
	"给 Sunday 发消息...": "給 Sunday 發訊息...",
	"给 Sunday 发送任务...": "給 Sunday 發送任務...",
	"继承全局策略：{0}": "繼承全域策略：{0}",
	"继承全局（当前：{0}）": "繼承全域（目前：{0}）",
	继续编辑: "繼續編輯",
	"继续问…": "繼續問…",
	绿色: "綠色",
	缓存: "緩存",
	缓存命中率: "快取命中率",
	"缓存（": "快取（",
	编排: "編排",
	编辑: "編輯",
	"编辑 {0}": "編輯 {0}",
	编辑供应商: "編輯供應商",
	编辑右侧面板布局: "編輯右側面板佈局",
	编辑定时任务: "編輯定時任務",
	编辑工作流: "編輯工作流程",
	编辑待发送内容: "編輯待寄內容",
	编辑文件: "編輯文件",
	编辑条件: "編輯條件",
	编辑模型: "編輯模型",
	编辑消息: "編輯訊息",
	编辑笔记全文: "編輯筆記全文",
	编辑节点: "編輯節點",
	编辑连线条件: "編輯連線條件",
	缺少可打开的附件标识: "缺少可開啟的附件標識",
	缺少可读取的文本路径: "缺少可讀取的文字路徑",
	网关: "網關",
	网关运行中: "閘道運作中",
	网格吸附已关闭: "網格吸附已關閉",
	网格吸附已开启: "網格吸附已開啟",
	网格视图: "網格視圖",
	置顶: "置頂",
	置顶会话: "置頂會話",
	置顶项目: "置頂項目",
	翻译: "翻譯",
	耗时: "耗時",
	"耗时 ": "耗時",
	"耗时 {0} s": "耗時 {0} s",
	"耗时 —": "耗時 —",
	聊天: "聊天",
	聚焦选中: "聚焦選中",
	"背景板 / 侧边栏": "背景板 / 側邊欄",
	能力: "能力",
	能力分类: "能力分類",
	"能力的模型。保存到": "能力的模型。保存到",
	自动: "自動",
	自动检查: "自動檢查",
	"自动模式按 WSL → Git Bash → PowerShell 的顺序选择可用 shell；手动选择的 shell 不可用时也会按此顺序回退。": "自動模式依 WSL → Git Bash → PowerShell 的順序選擇可用 shell；手動選擇的 shell 不可用時也會依此順序回退。",
	"自动继续的内存阈值（GB）": "自動繼續的記憶體閾值（GB）",
	"自动继续的内存阈值（GB）：可用内存 = 物理内存 + 页面文件还能分配的量。调高更保守，但要等更久。": "自動繼續的記憶體閾值（GB）：可用記憶體 = 實體記憶體 + 頁面檔案還能分配的量。調高更保守，但要等更久。",
	"自动（内置声明）": "自動（內建聲明）",
	自定义: "自訂",
	"自定义工作流节点。": "自訂工作流程節點。",
	自定义接口: "自訂介面",
	自定义证书: "自訂證書",
	自检: "自檢",
	"自迭代 (loop)": "自迭代 (loop)",
	节流: "節流",
	"节流 {0}s": "節流 {0}s",
	节点: "節點",
	"节点 {0} · 画布元素 {1}": "節點 {0} · 畫布元素 {1}",
	节点分类: "節點分類",
	节点参数: "節點參數",
	节点已对齐: "節點已對齊",
	节点已横向分布: "節點已橫向分佈",
	节点已纵向分布: "節點已縱向分佈",
	节点标题: "節點標題",
	节点目录: "節點目錄",
	节点目录筛选: "節點目錄篩選",
	"英 {0} 美 {1}": "英 {0} 美 {1}",
	"范围 {0}-{1} 行": "範圍 {0}-{1} 行",
	"范围进度，尚未独立评估": "範圍進度，尚未獨立評估",
	草稿: "草稿",
	莓果渐变: "莓果漸變",
	"莓紫、灰蓝与青绿的横向渐变。": "莓紫、灰藍與青綠的橫向漸層。",
	获取网页: "取得網頁",
	"获取网页 {0}": "取得網頁 {0}",
	蓝色: "藍色",
	行: "行",
	行内代码: "行內程式碼",
	"补齐缺少的端口（": "補齊缺少的連接埠（",
	表单说明: "表單說明",
	表格: "表格",
	覆盖: "覆蓋",
	"规则会统一追加到 sub_agent 调用纪律之后。任务类型匹配时，为主 Agent 提供建议的子代理类型、模型与思考强度范围。": "規則會統一追加到 sub_agent 呼叫紀律之後。任務類型配對時，為主 Agent 提供建議的子代理人類型、模型與思考強度範圍。",
	视图切换: "視圖切換",
	视觉: "視覺",
	角色: "角色",
	角色分配: "角色分配",
	解释: "解釋",
	解锁: "解鎖",
	"解锁 {0}": "解鎖 {0}",
	触发器: "觸發器",
	"触发器 ID 不能为空": "觸發器 ID 不能為空",
	"触发器 ID 已存在：{0}": "觸發器 ID 已存在：{0}",
	"触发器 {0}": "觸發器 {0}",
	触发器列表: "觸發器列表",
	"触发器已保存。": "觸發器已儲存。",
	触发器激活: "觸發器激活",
	触发器类型: "觸發器類型",
	计划: "計劃",
	计划更新失败: "計畫更新失敗",
	"计划：{0} 步": "計畫：{0} 步",
	"让 agent 完成的目标…": "讓 agent 完成的目標…",
	记忆: "記憶",
	记忆名称: "記憶名稱",
	"记忆就是普通文件：写在这里的，助手在之后的每个会话里都能读到。": "記憶就是普通文件：寫在這裡的，助手在之後的每個會話裡都能讀到。",
	记忆档位: "記憶檔位",
	记忆续跑: "記憶續跑",
	记忆编辑: "記憶編輯",
	记忆阅读: "記憶閱讀",
	设为预设首选: "設為預設首選",
	设备: "設備",
	"设备 ID": "設備 ID",
	设备与工作环境: "設備與工作環境",
	设置: "設定",
	设置分区: "設定分區",
	"设置界面语言、网络连接与运行偏好。": "設定介面語言、網路連線與執行偏好。",
	设计创作: "設計創作",
	询问: "詢問",
	该供应商下还没有模型: "該供應商下方還沒有模型",
	该目录已在列表中: "該目錄已在清單中",
	该组还没有模型: "該組還沒有模型",
	该连线已经存在: "該連線已經存在",
	详情: "詳情",
	详细调整: "詳細調整",
	"说明何时使用，供 Agent 检索": "說明何時使用，以供 Agent 檢索",
	"说明希望如何处理…": "說明希望如何處理…",
	"请先保存工作流并解决冲突，再激活触发器": "請先儲存工作流程並解決衝突，再啟動觸發器",
	"请先新增供应商，再添加模型": "請先新增供應商，再新增模型",
	"请先添加供应商/模型（设置 → 模型与供应商）": "請先新增供應商/模型（設定 → 模型）",
	请先选择会话: "請先選擇會話",
	请先选择供应商: "請先選擇供應商",
	"请填写必填输入：{0}": "請填入必填輸入：{0}",
	请求中: "請求中",
	"请输入有效 JSON：{0}": "請輸入有效 JSON：{0}",
	"请选择完整归档的保存位置…": "請選擇完整歸檔的保存位置…",
	读: "讀",
	"读取 {0}": "讀取 {0}",
	读取中: "讀取中",
	"读取中…": "讀取中…",
	"读取了{0}个文件": "讀取了{0}個文件",
	"读取了{0}个文件…": "讀取了{0}個檔案…",
	读取失败: "讀取失敗",
	读取定时任务失败: "讀取定時任務失敗",
	读取文件: "讀取文件",
	读取运行记录失败: "讀取執行記錄失敗",
	"读取运行记录…": "讀取運轉記錄…",
	"读取运行详情失败：{0}": "讀取運行詳情失敗：{0}",
	调度: "調度",
	调度方式: "調度方式",
	调整主界面: "調整主介面",
	"调整内容区的信息密度。": "調整內容區的資訊密度。",
	调整子代理面板宽度: "調整子代理面板寬度",
	调整宽高: "調整寬高",
	调整控件: "調整控件",
	"调整此任务的执行时间、指令和运行方式。": "調整此任務的執行時間、指令和運作方式。",
	调整背景板和侧边栏: "調整背景板與側邊欄",
	调整输入栏: "調整輸入欄",
	调用: "調用",
	"调用 MCP 工具": "呼叫 MCP 工具",
	"调用一次 (none)": "呼叫一次 (none)",
	"调用了{0}个工具": "呼叫了{0}個工具",
	"调用另一个工作流。": "呼叫另一個工作流程。",
	"调用智能体执行任务，可按需使用工具。": "呼叫智能體執行任務,可按需使用工具。",
	"象牙白与石墨灰的纯色主题。": "象牙白與石墨灰的純色主題。",
	负责人: "負責人",
	"负责逐工具能力边界，不在这里重复配置。": "負責逐工具能力邊界，不在這裡重複配置。",
	账号: "帳號",
	账号与设备: "帳號與設備",
	"账号绑定命令将在桌面 Tauri 运行时启用。": "帳號綁定指令將在桌面 Tauri 執行時啟用。",
	资料: "資料",
	"资料 / 记忆 / 方案 — 一个入口三块内容。": "資料 / 記憶 / 方案 — 一個入口三塊內容。",
	资料库: "庫",
	"资料库 › {0}": "庫 › {0}",
	"资料库 › 资料": "庫 › 資料",
	资料库分区: "庫分區",
	资料库还是空的: "庫還是空的",
	资源: "資源",
	超时: "逾時",
	"超时 ": "逾時",
	"超时 (秒)": "逾時 (秒)",
	"超时秒数 timeout": "超時秒數 timeout",
	"超时（秒）": "超時（秒）",
	超高: "超高",
	跟随系统: "跟隨系統",
	"跨项目共享的记忆 — 模型在会话里读它，你在这里整理它。": "跨項目共享的記憶 — 模型在會話裡讀它，你在這裡整理它。",
	"跨项目查找会话、消息、方案与文件。": "跨專案尋找會話、訊息、方案與文件。",
	路径: "路徑",
	跳过: "跳過",
	转到注册: "前往註冊",
	转换: "轉換",
	"转换（兼容）": "轉換(相容)",
	轻: "輕",
	输入: "輸入",
	"输入你的回答…": "輸入你的答案…",
	"输入关键词搜索任务、插件或文件": "輸入關鍵字搜尋任務、外掛程式或文件",
	"输入内容...": "輸入內容...",
	"输入内容…": "輸入內容…",
	"输入必须是对象：{0}": "輸入必須是物件：{0}",
	"输入必须是数字：{0}": "輸入必須是數字：{0}",
	"输入必须是数组：{0}": "輸入必須是數組：{0}",
	输入栏: "輸入欄",
	"输入框里的“询问 / 自动 / 完全访问”是当前会话的实时状态；切换到自动或完全访问会立即放行待审批操作。": "輸入框裡的「詢問 / 自動 / 完全存取」是目前會話的即時狀態；切換到自動或完全存取會立即放行待審批操作。",
	输入端口: "輸入端口",
	输入端口类型: "輸入埠類型",
	输入输出: "輸入輸出",
	输出: "輸出",
	"输出工作流结果。": "輸出工作流程結果。",
	"输出格式（文本说明，可选）": "輸出格式（文字說明，可選）",
	输出端口: "輸出端口",
	"输出端口 = JSON 字段（强制 JSON 输出）": "輸出埠 = JSON 欄位（強制 JSON 輸出）",
	"输出端口 = JSON 键名（stdout 是 JSON 时自动拆分）": "輸出埠 = JSON 鍵名（stdout 是 JSON 時自動分割）",
	"输出端口 = 给同名变量赋值": "輸出埠 = 為同名變數賦值",
	输出端口类型: "輸出埠類型",
	"输出预设的常量值。": "输出预设的常量值。",
	过程: "過程",
	过程图标颜色: "過程圖示顏色",
	过程图标颜色十六进制值: "過程圖示顏色十六進位值",
	运行: "運行",
	"运行 ID": "運行 ID",
	"运行 {0}": "運行 {0}",
	"运行一条 Shell 命令。": "运行一条 Shell 命令。",
	运行与适配: "運轉與適配",
	运行中: "執行中",
	"运行中…": "運行中…",
	运行事件: "運行事件",
	运行历史: "運行歷史",
	运行命令: "運行指令",
	运行失败: "運行失敗",
	"运行失败：{0}": "運行失敗：{0}",
	运行整个工作流: "運行整個工作流程",
	运行时: "運行時",
	运行模式: "運行模式",
	运行模式与权限参数: "運作模式與權限參數",
	"运行模式与权限：{0} · {1}": "運作模式與權限：{0} · {1}",
	运行模式选项: "運行模式選項",
	运行此节点: "運行此節點",
	运行状态: "運作狀態",
	运行策略: "運行策略",
	运行结果: "運行結果",
	"运行节点…": "運行節點…",
	运行详情: "運行詳情",
	运行输入: "運行輸入",
	"运行输入必须是 JSON 对象": "運行輸入必須是 JSON 對象",
	"运行输入（JSON，可选）": "運行輸入（JSON，可選）",
	运行进度: "運行進度",
	运行链路: "運行鏈路",
	返回: "返回",
	返回主会话: "返回主會話",
	返回主界面: "返回主介面",
	返回会话: "返回會話",
	"返回会话（Esc）": "返回會話（Esc）",
	返回列表: "返回列表",
	返回学习: "返回學習",
	返回对话: "返回對話",
	返回登录: "返回登入",
	还原: "還原",
	"还没有 Markdown 笔记。": "還沒有 Markdown 筆記。",
	还没有供应商: "還沒有供應商",
	"还没有内容。": "還沒有內容。",
	还没有定时任务: "還沒有定時任務",
	还没有工作模式: "還沒有工作模式",
	"还没有归档 — 在文件卡片的菜单里「归到文件夹」就会出现在这里。": "還沒有歸檔 — 在文件卡的選單裡「歸到資料夾」就會出現在這裡。",
	"还没有摘要 — 打开写第一段。": "還沒有摘要 — 開啟寫第一段。",
	"还没有收藏的方案 — 在方案卡片的菜单里「添加到收藏」。": "還沒有收藏的方案 — 在方案卡的選單裡「加入到收藏」。",
	还没有方案: "還沒有方案",
	还没有模型组: "還沒有模型組",
	还没有运行历史: "還沒有運行歷史",
	"还没有运行记录。": "還沒有運行記錄。",
	还没有项目有记忆: "還沒有項目有記憶",
	这一层还没有文件: "這一層還沒有文件",
	这一行没有可打开的文件路径: "這一行沒有可開啟的檔案路徑",
	"这个子代理还没有产生过程记录。": "這個子代理還沒有產生過程記錄。",
	这个文件夹还是空的: "這個資料夾還是空的",
	"这个文件夹还是空的 — 点右上角「新建方案」，它会建在这里。": "這個資料夾還是空的 — 點右上角「新建方案」，它會建在這裡。",
	"这个文件夹里还没有记忆文件。": "這個資料夾裡還沒有記憶檔。",
	这个模式可以使用全部工具: "這個模式可以使用全部工具",
	"这个状态下暂无任务。": "這個狀態下暫無任務。",
	"这个状态下暂无方案。": "這個狀態下暫無方案。",
	"这个账号还没有已登记设备。": "這個帳號還沒有已登記設備。",
	"这些信息用于连接模型服务。": "這些資訊用於連結模型服務。",
	"这些设置只作为新会话的起点，不会静默改变已经运行的任务。": "這些設定只作為新會話的起點，不會靜默改變已經執行的任務。",
	这条消息没有可用的回合: "這則訊息沒有可用的回合",
	"这段引用在文档中出现多次，无法安全锁定；请在编辑态框选。": "這段引用在文件中出現多次，無法安全鎖定；請在編輯態框選。",
	这片记忆还是空的: "這片記憶還是空的",
	"这里还没有可显示的知识点；先在学习会话中让 AI 建立知识网。": "這裡還沒有可顯示的知識點；先在學習會話中讓 AI 建立知識網。",
	这里还没有子文件夹: "這裡還沒有子資料夾",
	进度: "進度",
	进程日志: "進程日誌",
	进行中: "進行中",
	进阶: "進階",
	"远程图片仅在 Study 中显示：{0}": "遠端圖片僅在 Study 中顯示：{0}",
	"远端工作流有更新，请处理冲突": "遠端工作流程有更新，請處理衝突",
	"连接一个可用的模型服务。": "連結一個可用的模型服務。",
	连接信息: "連線訊息",
	连接异常: "連線異常",
	连线已更新: "連線已更新",
	迭代模式: "迭代模式",
	"追加加载的文件（addition）": "追加載入的檔案（addition）",
	退出条件: "退出條件",
	"退出条件（Python 表达式）": "退出條件（Python 表達式）",
	"退出码 ": "退出碼",
	"退出码 {0}": "退出碼 {0}",
	退出账号: "退出帳號",
	"适合长时间处理任务与配置。": "適合長時間處理任務與配置。",
	适应画布: "適應畫布",
	"选中文字后右键，即可解释、询问或翻译。": "選取文字後右鍵，即可解釋、詢問或翻譯。",
	选填: "選填",
	"选填，如限速、用途、注意事项等": "選填，如限速、用途、注意事項等",
	"选填，留空时使用模型 ID": "選填，留空時使用模型 ID",
	选择: "選擇",
	"选择 {0}": "選擇 {0}",
	"选择一个工作目录，系统会为项目准备基础配置。": "選擇一個工作目錄，系統會為專案準備基礎配置。",
	"选择一个已登记的项目继续工作。": "選擇一個已登記的項目繼續工作。",
	"选择主题随系统变化、固定在一个模式，或按时段自动切换。": "選擇主題隨系統變化、固定在一個模式，或依時段自動切換。",
	选择供应商: "選擇供應商",
	"选择官方模板，或手动填写服务信息。": "選擇官方模板，或手動填寫服務資訊。",
	选择工作模式: "選擇工作模式",
	"选择工作流 JSON 文件": "選擇工作流程 JSON 文件",
	选择工作环境: "選擇工作環境",
	选择已有照片: "選擇已有照片",
	选择已登记项目: "選擇已登記項目",
	"选择应用界面的显示语言。不会更改对话内容或模型的回答语言。": "選擇應用程式介面的顯示語言。不會更改對話內容或模型的回答語言。",
	选择或填写项目地址: "選擇或填寫項目地址",
	"选择或输入模型 ID": "選擇或輸入模型 ID",
	选择模型: "選擇模型",
	选择模型组: "選擇模型組",
	"选择模板后，按官方页面申请 API key；免费模型通常有额度或容量限制。": "選擇範本後，按官方頁面申請 API key；免費模型通常有額度或容量限制。",
	选择此目录: "選擇此目錄",
	选择目录: "選擇目錄",
	选择要放入: "選擇要放入",
	选择附件来源: "選擇附件來源",
	选择项目: "選擇項目",
	"选择项目后查看成果库。": "選擇專案後查看成果庫。",
	选择项目目录: "選擇項目目錄",
	透明度: "透明度",
	"逐工具白名单、工具模式与扩展权限分别管理": "逐工具白名單、工具模式與擴充權限分別管理",
	通用: "通用",
	通用文件夹: "通用資料夾",
	通过对话创建笔记: "透過對話創造筆記",
	速率限制: "速率限制",
	"遍历数组 (map)": "遍歷陣列 (map)",
	配图: "配圖",
	配对新设备: "配對新設備",
	配置: "配置",
	"配置 sub_agent 调用提示词，指导主 Agent 如何与何时委派子 Agent（model/mode 等）。": "設定 sub_agent 呼叫提示詞，指導主 Agent 如何與何時委派子 Agent（model/mode 等）。",
	"配置任务的执行时间、指令和运行方式。": "設定任務的執行時間、指令和運作方式。",
	配置完成: "配置完成",
	配置文件: "設定文件",
	配置模型供应商: "配置模型供應商",
	采用远端版本: "採用遠端版本",
	重做: "重做",
	"重做（Ctrl/Cmd+Shift+Z）": "重做（Ctrl/Cmd+Shift+Z）",
	重合区域: "重疊區域",
	"重合区域：": "重疊區域：",
	重命名: "重新命名",
	"重命名会话 {0}": "重新命名會話 {0}",
	"重命名失败：{0}": "重新命名失敗：{0}",
	重命名方案: "重新命名方案",
	重命名模型组: "重新命名模型組",
	重新下载: "重新下載",
	重新显示首次引导: "重新顯示首次引導",
	重新检查: "重新檢查",
	重试: "重試",
	重试中: "重試中",
	"重试中 {0}/{1}": "重試中 {0}/{1}",
	重试次数: "重試次數",
	重连中: "重連中",
	钩子: "鉤子",
	钩子·已信任: "鉤子·已信任",
	链接: "鏈接",
	锁定选中内容: "鎖定選取內容",
	错误处理: "錯誤處理",
	错误输出: "錯誤輸出",
	"长期驻留（轮次结束后继续运行）": "長期駐留（輪次結束後繼續運轉）",
	问题: "問題",
	间隔: "間隔",
	间隔秒数: "間隔秒數",
	"间隔触发器需要 every_seconds": "間隔觸發器需要 every_seconds",
	"阈值需要是 0.5 到 1024 之间的数字（GB）": "閾值需要是 0.5 到 1024 之間的數字（GB）",
	"队列 ID": "佇列 ID",
	队列与历史: "隊列與歷史",
	队列优先级: "佇列優先權",
	"队列刷新失败：{0}": "佇列刷新失敗：{0}",
	队列视图: "佇列視圖",
	队列运行详情: "佇列運行詳情",
	防抖: "防手震",
	"防抖 {0}s": "防手震 {0}s",
	防抖模式: "防手震模式",
	附件: "附件",
	"附件上传失败：{0}": "附件上傳失敗：{0}",
	附件预览失败: "附件預覽失敗",
	附件预览已读取: "附件預覽已讀取",
	降级输出: "降級輸出",
	降级输出端口: "降級輸出埠",
	降级默认值: "降級預設值",
	"限速 {0}/{1}s": "限速 {0}/{1}s",
	随轮次结束清理: "隨輪次結束清理",
	隐藏已移除: "隱藏已移除",
	"雾蓝到奶油白的浅色渐变。": "霧藍到奶油白的淺色漸層。",
	需压缩: "需壓縮",
	需确认: "需確認",
	需要你确认: "需要你確認",
	"需要你确认，共 {0} 项": "需要你確認，共 {0} 項",
	青色: "青色",
	面板: "面板",
	音视频: "影音",
	顶对齐: "頂對齊",
	项: "項",
	项目: "專案",
	"项目作用域的 sub_agent 配置，会覆盖全局配置。留空保存可回退到继承的全局 / 内置默认。": "專案作用域的 sub_agent 配置，會覆寫全域配置。留空保存可回退到繼承的全域 / 內建預設。",
	"项目作用域的元信息与 AGENTS.md 指令。": "計畫作用域的元資訊與 AGENTS.md 指令。",
	"项目保存工作目录、会话和运行配置。你也可以打开已使用过的目录。": "專案保存工作目錄、會話和運行配置。你也可以開啟已使用過的目錄。",
	"项目列表不可用，无法进入项目记忆": "項目清單不可用，無法進入項目記憶",
	项目名称: "項目名稱",
	项目图标: "項目圖標",
	项目图标与颜色: "項目圖示與顏色",
	项目地址: "項目地址",
	项目外观: "項目外觀",
	"项目将保存在当前设备。": "項目將保存在目前設備。",
	"项目尚未配置覆盖；选择策略并保存后，仅写入当前项目。": "項目尚未配置覆蓋；選擇策略並儲存後，僅寫入目前項目。",
	项目成果库: "計畫成果庫",
	项目操作: "專案操作",
	"项目文件和自动生成的 AGENTS.md 将存放在此目录。": "專案檔案和自動產生的 AGENTS.md 將存放在此目錄中。",
	项目目录: "專案目錄",
	项目规则: "項目規則",
	项目记忆: "項目記憶",
	"项目记忆按项目归档 — 先选一个项目，再整理它的记忆。": "項目記憶依項目歸檔 — 先選一個項目，再整理它的記憶。",
	项目设置: "項目設置",
	项目设置分区: "專案設定分區",
	"项目里进出的文件 — 用户上传、中间产物与最终产物。": "專案裡進出的檔案 — 使用者上傳、中間產物與最終產物。",
	项目颜色: "項目顏色",
	"项；文件本身不会被删除。": "項；檔案本身不會被刪除。",
	预览: "預覽",
	"预览 {0}": "預覽 {0}",
	预览排版: "預覽排版",
	预设颜色: "預設顏色",
	预设首选: "預設首選",
	频率: "頻率",
	颜色: "顏色",
	"颜色节点、透明度与界面密度": "顏色節點、透明度與介面密度",
	风险扫描: "風險掃描",
	首个执行: "首個執行",
	首次任务: "首次任務",
	首次使用引导: "首次使用引導",
	验证: "驗證",
	验证未通过: "驗證未通過",
	高: "高",
	"高危命令默认需要运行前确认（自动批准模式除外）。": "高危險指令預設需要執行前確認（自動核准模式除外）。",
	高级工具白名单: "進階工具白名單",
	高级设置: "進階設置",
	高级调整: "進階調整",
	"高级适配 JSON": "高階適配 JSON",
	"高级适配 JSON 必须是对象": "高階適配 JSON 必須是對象",
	默认: "預設",
	"默认值（空=哨兵跳过）": "預設值（空=哨兵跳過）",
	"默认内核 provider": "預設核心 provider",
	默认多模态解析模型: "預設多模態解析模型",
	"默认审批策略保存失败，已回滚：{0}": "預設審核策略儲存失敗，已回溯：{0}",
	默认搜索内核: "預設搜尋內核",
	默认模型: "預設模型",
	"（国内可达，推荐）· bing（英文/分词正常词可用）· ddg（海外备胎）。 外部工具（GPL/AGPL 等独立进程）经 subprocess/http 接入，需手动配置 JSONC。": "（國內可達，建議）· bing（英文/分詞正常詞可用）· ddg（海外備胎）。 外部工具（GPL/AGPL 等獨立進程）經 subprocess/http 接入，需手動設定 JSONC。",
	"（支持": "（支持",
	"（无）": "（無）",
	"（日志为空）": "（日誌為空）",
	"（暂无日志输出）": "（暫無日誌輸出）",
	"（检查网络后重试）": "（檢查網路後重試）",
	"（空指令）": "（空指令）",
	"（统一配置目录）。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。": "（統一配置目錄）。專案級規則請在「專案設定 → 專案」內編輯，兩者會相加註入系統提示字。",
	"（还没有内容）": "（還沒有內容）",
	"（还没有摘要）": "（還沒有摘要）",
	"（默认 work_root）": "（預設 work_root）",
	"（默认模型）": "（預設模型）",
	"＋ 新增模型": "＋ 新增模型",
	"＋ 新建供应商": "＋ 新建供應商",
	"＋ 追加文件": "＋ 追加文件",
	"，且无法恢复。": "，且無法恢復。",
	"，但没有适用于本平台的安装包（可到发布页查看）": "，但沒有適用於本平台的安裝包（可到發布頁查看）",
	"，全局叠加到每个工作区（工作区自己的 load_context.jsonc 在其上叠加）。CLI：": "，全域疊加到每個工作區（工作區自己的 load_context.jsonc 在其上疊加）。 CLI：",
	"，移动端为应用私有技能目录）。": "，行動端為應用私有技能目錄）。",
	"，里面的条目也会一起删掉": "，裡面的條目也會一起刪掉",
	"：暂无可配置参数": "：暫無可設定參數",
	"thinking.off": "關閉",
	"保存修改？": "儲存修改？",
	丢弃修改: "捨棄修改",
	"未能保存，请检查修改后重试。": "無法儲存，請檢查修改後重試。",
	自动恢复阈值: "自動恢復門檻",
	子代理指南: "子代理指南",
	代理地址: "代理位址",
	直连地址: "直接連線位址",
	"CA 证书": "CA 憑證",
	"请填写必填项并检查输入格式。": "請填寫必填欄位並檢查輸入格式。",
	"配置已保存，但未能完成同步：{0}": "設定已儲存，但無法完成同步：{0}",
	继续运行: "繼續執行",
	重试启动: "重試啟動",
	"新插件系统（预览）": "新外掛系統（預覽）",
	"与当前插件页互不影响。这里只验证清单、启停和卸载。": "與目前外掛頁面互不影響。這裡只驗證清單、啟停和卸載。",
	"还没有插件。在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。": "還沒有外掛。在外掛根目錄放一個只有 name 和 version 的 plugin.json 就會出現。",
	禁用: "停用",
	没有声明能力: "沒有宣告能力",
	"声明错误：{0}": "宣告錯誤：{0}",
	"加载错误 {0}": "載入錯誤 {0}",
	"卸载 {0}？data 目录会保留。": "卸載 {0}？data 目錄會保留。",
	"已卸载 {0}，data 目录保留。": "已卸載 {0}，data 目錄保留。",
	会修改数据: "會修改資料",
	"sha256（可选）": "sha256（可選）",
	"{0} 条匹配": "{0} 條匹配",
	"内核（不可替换）": "核心（不可替換）",
	"加载配置中…": "載入設定中…",
	压缩包: "壓縮包",
	可替换模块: "可替換模組",
	"字段 {0} 需要合法的 JSON。": "欄位 {0} 需要合法的 JSON。",
	"已保存 {0} 的配置。": "已儲存 {0} 的設定。",
	"当前环境没有桌面窗口，插件窗口只能在桌面端打开。": "目前環境沒有桌面視窗，插件視窗只能在桌面端開啟。",
	"打开窗口 {0}": "開啟視窗 {0}",
	收起配置: "收起設定",
	"更新（同名替换，data 保留）": "更新（同名替換，data 保留）",
	"查行为表：模块名或片段（如 prompt、plugin_system.host）": "查行為表：模組名或片段（如 prompt、plugin_system.host）",
	查询: "查詢",
	没有声明依赖: "沒有宣告依賴",
	"清单、启停、安装、更新与卸载都在这里。": "清單、啟停、安裝、更新與解除安裝都在這裡。",
	"确定执行 {0}？": "確定執行 {0}？",
	"确定执行 {0}？该操作会修改数据。": "確定執行 {0}？該操作會修改資料。",
	"自定义配置面板加载失败：{0}": "自訂設定面板載入失敗：{0}",
	"这个插件没有可配置项。": "這個插件沒有可設定項。",
	筛选文档: "篩選文檔",
	"Wiki 目录": "Wiki 目錄",
	目录: "目錄",
	文档导航: "文檔導覽",
	没有匹配的文档: "沒有符合的文檔",
	没有可用的文档: "沒有可用的文檔",
	"data 目录会保留": "data 目錄會保留",
	"{0} / {1}": "{0} / {1}",
	"{0} 个已启用": "{0} 個已啟用",
	"{0} 个插件": "{0} 個外掛",
	"{0} 个需要处理": "{0} 個需要處理",
	"依赖：{0}": "依賴：{0}",
	入口: "入口",
	全局: "全域",
	"分屏打开 {0}": "分割畫面開啟 {0}",
	"卸载 {0}": "卸載 {0}",
	"卸载插件？": "卸載外掛？",
	启动失败: "啟動失敗",
	"启用 {0}": "啟用 {0}",
	"在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。": "在外掛根目錄放一個只有 name 和 version 的 plugin.json 就會出現。",
	声明错误: "宣告錯誤",
	复制安装路径: "複製安裝路徑",
	安全模式已跳过: "安全模式已略過",
	安装或更新插件: "安裝或更新外掛",
	安装来源: "安裝來源",
	安装来源地址: "安裝來源位址",
	已停止: "已停止",
	"已安装 {0}": "已安裝 {0}",
	"已更新 {0}": "已更新 {0}",
	"换个关键词，或清除筛选条件。": "換個關鍵字，或清除篩選條件。",
	"插件代码已更新，重启应用后模块覆盖和全局脚本将生效。": "外掛程式碼已更新，重新啟動應用程式後模組覆蓋與全域腳本將生效。",
	插件配置: "外掛設定",
	"搜索插件、能力或路径": "搜尋外掛、能力或路徑",
	收起安装: "收起安裝",
	"更新会覆盖同名插件，data 目录会保留。": "更新會覆蓋同名外掛，data 目錄會保留。",
	未声明能力: "未宣告能力",
	"本地目录、压缩包或链接，三种来源共用一条流程。": "本機目錄、壓縮檔或連結，三種來源共用同一流程。",
	查询行为表: "查詢行為表",
	"模块名或片段（如 prompt、plugin_system.host）": "模組名稱或片段（如 prompt、plugin_system.host）",
	正在切换: "正在切換",
	正在启动: "正在啟動",
	"没有加载错误。": "沒有載入錯誤。",
	没有匹配的插件: "沒有符合的外掛",
	没有描述: "沒有描述",
	清除筛选: "清除篩選",
	"禁用 {0}": "停用 {0}",
	等待启动: "等待啟動",
	筛选插件: "篩選外掛",
	缺失: "缺少",
	行为表查询与加载错误: "行為表查詢與載入錯誤",
	诊断与行为表: "診斷與行為表",
	运行就绪: "執行就緒",
	还没有插件: "還沒有外掛",
	需要处理: "需要處理",
	"（缺 {0}，可用 pip 安装；不阻止安装）": "（缺 {0}，可用 pip 安裝；不阻止安裝）",
	自定义配置面板加载失败: "自訂設定面板載入失敗",
	无法加载插件: "無法載入外掛",
	"检查后台连接后再试一次。": "檢查後台連線後再試一次。",
	再试一次: "再試一次",
	"QQ robot": "QQ robot",
	插件页面: "插件页面",
	源代码与许可证: "源代码与许可证",
	"当前显示缓存目录；安装时会重新核对 GitHub 最新发布。": "当前显示缓存目录；安装时会重新核对 GitHub 最新发布。",
	插件市场: "插件市场",
	"从 GitHub 安装插件": "从 GitHub 安装插件",
	插件能力: "插件能力",
	"暂时无法获取市场目录，请检查网络后重试。": "暂时无法获取市场目录，请检查网络后重试。",
	"正在连接插件市场…": "正在连接插件市场…",
	版本暂不可用: "版本暂不可用",
	"独立发布，按需安装。网络拓展可用时自动优化下载，安装前校验文件。": "独立发布，按需安装。网络拓展可用时自动优化下载，安装前校验文件。",
	视频与字幕检索: "视频与字幕检索",
	内容与信息: "内容与信息",
	重新连接: "重新连接",
	每日内容简报: "每日内容简报",
	消息与协作: "消息与协作",
	刷B站: "刷B站",
	"QQ 私聊与群聊": "QQ 私聊与群聊",
	已安装: "已安装",
	"下载并校验中…": "下载并校验中…",
	持久会话: "持久会话",
	消息提醒: "消息提醒",
	暂不可用: "暂不可用",
	changed: "changed",
	有新版本: "有新版本",
	审批与文件投递: "审批与文件投递",
	"插件已安装，可在“已安装”中配置和管理。": "插件已安装，可在“已安装”中配置和管理。",
	"把 Sunday 接入 QQ 私聊与群聊，保留会话、审批续跑与文件投递。": "把 Sunday 接入 QQ 私聊与群聊，保留会话、审批续跑与文件投递。",
	"读取视频字幕、整理值得看的内容，生成日报并发送提醒。": "读取视频字幕、整理值得看的内容，生成日报并发送提醒。",
	"Assistant 显示": "Assistant 顯示",
	"只影响界面显示：是否用气泡、是否自动拆分，以及显示的名称与头像；对话记录、上下文和消息协议都不变。": "只影響介面顯示：是否使用氣泡、是否自動拆分，以及顯示的名稱與頭像；對話記錄、上下文和訊息協定都不變。",
	"Assistant 可选择是否使用消息气泡，开启后回复以气泡呈现，关闭时保持无边框正文。": "Assistant 可選擇是否使用訊息氣泡，開啟後回覆以氣泡呈現，關閉時保持無邊框正文。",
	使用消息气泡: "使用訊息氣泡",
	"自动气泡拆分会把一条长回复按段落与标题拆成多个气泡；代码块、公式和表格保持完整，关闭后整条回复只显示为一个气泡。": "自動氣泡拆分會把一則長回覆依段落與標題拆成多個氣泡；程式碼區塊、公式和表格保持完整，關閉後整則回覆只顯示為一個氣泡。",
	自动气泡拆分: "自動氣泡拆分",
	"显示名称：留空时使用默认名称（Assistant）。": "顯示名稱：留空時使用預設名稱（Assistant）。",
	"例如 Sunday": "例如 Sunday",
	"头像：上传一张图片并调整裁切；留空时显示名称首字母。": "頭像：上傳一張圖片並調整裁切；留空時顯示名稱首字母。",
	头像: "頭像",
	"例如 https://example.com/avatar.png": "例如 https://example.com/avatar.png",
	图层: "圖層",
	元素: "元素",
	未分层: "未分層",
	"在「{0}」内": "在「{0}」內",
	父层自动: "父層自動",
	"父层 z={0}": "父層 z={0}",
	"自动层（按文档顺序，后绘制的在上）": "層內自動子層（同一塊裡按文件順序，後繪製的在上）",
	关闭编辑器: "關閉編輯器",
	收起面板: "收起面板",
	展开面板: "展開面板",
	编辑模式: "編輯模式",
	"编辑模式已关闭，界面可正常操作。": "編輯模式已關閉，介面可正常操作。",
	不保存修改并退出: "不儲存修改並退出",
	"在界面上点选组件，或从下面选择。": "在介面上點選元件，或從下方選擇。",
	"正在预览真实界面，修改会立即生效。": "正在預覽真實介面，修改會立即生效。",
	属性: "屬性",
	"先选择一个组件。": "先選擇一個元件。",
	"这个组件是业务入口，只能调整外观，不能移动或隐藏。": "這個元件是業務入口，只能調整外觀，不能移動或隱藏。",
	文字颜色: "文字顏色",
	背景颜色: "背景顏色",
	"自动（跟随页面）": "自動（跟隨頁面）",
	锚点: "錨點",
	横向: "橫向",
	纵向: "縱向",
	不锚定: "不錨定",
	横向锚点: "橫向錨點",
	纵向锚点: "縱向錨點",
	横向距离: "橫向距離",
	纵向距离: "縱向距離",
	"锚点=到父容器某条边的距离，不会小于 0。": "錨點=到父容器某條邊的距離，不會小於 0。",
	自定义颜色: "自訂顏色",
	透明: "透明",
	主区域底色: "主區域底色",
	主区域柔和底色: "主區域柔和底色",
	应用底色: "應用底色",
	输入区底色: "輸入區底色",
	控件底色: "控件底色",
	背景颜色令牌无效: "背景顏色令牌無效",
	圆角: "圓角",
	间距: "間距",
	字号: "字號",
	层级: "層級",
	"显示/隐藏图层": "顯示/隱藏圖層",
	"锁定/解锁图层": "鎖定/解鎖圖層",
	"第 {0} 层": "第 {0} 層",
	显示: "顯示",
	清除这个组件的修改: "清除這個元件的修改",
	有未发布修改: "有未發佈修改",
	已同步: "已同步",
	发布: "發佈",
	受保护: "受保護",
	仅外观: "僅外觀",
	可编辑: "可編輯",
	"文件不是有效的主题 JSON": "檔案不是有效的主題 JSON",
	编辑布局: "編輯版面",
	打开编辑器: "開啟編輯器",
	"进入可视化编辑器，调整组件的颜色、背景、圆角、字号与层级；修改会立即预览，发布后保存。": "進入視覺化編輯器，調整元件的顏色、背景、圓角、字號與層級；修改會立即預覽，發佈後儲存。",
	基础样式: "基礎樣式",
	窄于: "窄於",
	按当前宽度加断点: "依目前寬度加斷點",
	删除这个断点: "刪除這個斷點",
	"正在编辑窄屏覆盖，只影响该宽度以下。": "正在編輯窄螢幕覆寫，只影響該寬度以下。",
	"正在编辑这一条，只影响它自己。": "正在編輯這一條，只影響它自己。",
	横向位置: "橫向位置",
	纵向位置: "縱向位置",
	背景素材: "背景素材",
	选择图片: "選擇圖片",
	更换图片: "更換圖片",
	图片位置: "圖片位置",
	图片缩放: "圖片縮放",
	拖动九宫格选择图片显示的部分: "拖動九宮格選擇圖片顯示的部分",
	"九宫格就是实际显示的部分，拖动可直接改取景。": "九宮格就是實際顯示的部分，拖動可直接改取景。",
	模板样式: "樣式模板",
	允许溢出组件: "允許溢出元件",
	"图片过大，单张不能超过 1.5MB": "圖片過大，單張不能超過 1.5MB",
	图片读取失败: "圖片讀取失敗",
	对齐与分布: "對齊與分佈",
	右对齐: "右對齊",
	垂直居中: "垂直置中",
	底对齐: "底對齊",
	水平分布: "水平分佈",
	垂直分布: "垂直分佈",
	top: "上",
	right: "右",
	bottom: "下",
	left: "左",
	上: "上",
	右: "右",
	下: "下",
	左: "左",
	颜色样式: "顏色樣式",
	纯色: "純色",
	渐变: "漸層",
	玻璃: "玻璃",
	高透: "高透",
	低透: "低透",
	高透玻璃: "高透玻璃",
	低透玻璃: "低透玻璃",
	玻璃样式: "玻璃樣式",
	"整个区域换成现成玻璃材质，不再单独调色。": "整個區域換成現成玻璃材質，不再單獨調色。",
	适应方式: "適應方式",
	铺满: "鋪滿",
	完整显示: "完整顯示",
	平铺: "平鋪",
	拉伸: "拉伸",
	"支持 PNG、JPEG、GIF、WebP、AVIF、SVG；动图会照常播放。": "支援 PNG、JPEG、GIF、WebP、AVIF、SVG；動圖會照常播放。",
	实验性功能: "實驗性功能",
	实验性: "實驗性",
	"分屏文件预览（实验性）": "分屏檔案預覽（實驗性）",
	"图片、音视频、PDF、Office 与 Markdown 文件会在内置分屏里直接打开。功能仍在完善，遇到显示异常可以关闭，改回默认应用打开。": "圖片、音視頻、PDF、Office 與 Markdown 檔案會在內建分屏裡直接開啟。功能仍在完善，遇到顯示異常可以關閉，改回預設應用程式開啟。",
	玻璃材质: "玻璃材質",
	"开启后整个区域变成玻璃表面，上面的颜色、渐变或图片就是它的着色。": "開啟後整個區域變成玻璃表面，上面的顏色、漸層或圖片就是它的著色。",
	底色: "底色",
	上传图片: "上傳圖片",
	缩放: "縮放",
	请选择图片文件: "請選擇圖片檔案",
	"图片不能超过 12 MB": "圖片不能超過 12 MB",
	"图片读取失败，请换一张再试": "圖片讀取失敗，請換一張再試",
	"这张图片打不开，请换一张再试": "這張圖片打不開，請換一張再試",
	"无法处理这张图片，请换一张再试": "無法處理這張圖片，請換一張再試",
	拖动图片调整裁切位置: "拖曳圖片調整裁切位置",
	"拖动图片调整位置，用滑块缩放；圆圈内就是头像实际显示的部分。": "拖曳圖片調整位置，用滑桿縮放；圓圈內就是頭像實際顯示的部分。",
	头像大小: "頭像大小",
	圆角率: "圓角率",
	分组名称: "分組名稱",
	"删除分组 {0}": "刪除分組 {0}",
	"删除分组？": "刪除分組？",
	所属分组: "所屬分組",
	按分组筛选: "按分組篩選",
	新建分组: "新建分組",
	核心: "核心",
	移动到分组: "移動到分組",
	管理分组: "管理分組",
	"还没有分组。新建一个，把技能归类到瀑布流的各个分区。": "還沒有分組。新建一個，把技能歸類到瀑布流的各個分區。",
	"这个分组还没有技能。在卡片下方的分组菜单里把技能移进来。": "這個分組還沒有技能。在卡片下方的分組選單裡把技能移進來。",
	重命名分组: "重新命名分組",
	按事件筛选: "按事件篩選",
	"这个事件下没有 Hook。切回「全部」看看其他事件。": "這個事件下沒有 Hook。切回「全部」看看其他事件。",
	"会话「{0}」已完成，点击打开": "會話「{0}」已完成，點擊打開",
	"会话「{0}」执行失败，点击打开": "會話「{0}」執行失敗，點擊打開",
	打开会话: "打開會話",
	桌宠: "桌寵",
	"展开其余 {0} 项": "展開其餘 {0} 項",
	部分文件不存在: "部分檔案不存在",
	"调用 {0} 次": "調用 {0} 次",
	尚未调用: "尚未調用",
	"总调用 {0} 次": "總調用 {0} 次",
	关闭分屏: "關閉分屏",
	关闭最小屏: "關閉最小螢幕",
	"内置浏览器还没就绪（宿主尚未注册浏览器入口）": "內建瀏覽器還沒就緒（宿主尚未註冊瀏覽器入口）",
	内置浏览器需要在桌面应用里使用: "內建瀏覽器需要在桌面應用裡使用",
	"分屏 · {0} 个，已折叠（窗口太小）": "分屏 · {0} 個，已摺疊（視窗太小）",
	"分屏已折叠 · {0} 块": "分屏已摺疊 · {0} 塊",
	"可拖可缩的小窗，不动当前布局": "可拖可縮的小窗，不動目前版面",
	"呈现形式：{0}": "呈現形式：{0}",
	在当前页打开链接: "在目前頁面開啟連結",
	"当前窗口放不下分屏：可先开启紧凑分屏，或把窗口调宽后重试": "目前視窗放不下分割畫面：可先開啟精簡分割，或把視窗調寬後重試",
	打开浏览器: "開啟瀏覽器",
	"把标签拖到这里，或者直接打开内容": "把標籤拖到這裡，或直接開啟內容",
	把网页提回前面: "把網頁提回前面",
	把网页置底: "把網頁置底（框留著）",
	"拖动中段调整 · 吸附 25/50/75（Alt 关闭）· 双击均分 · 右键更多操作 · Esc 撤回": "拖曳中段調整 · 吸附 25/50/75（Alt 關閉）· 雙擊均分 · 右鍵更多操作 · Esc 撤回",
	放回分屏: "放回分屏",
	"无法读取剪贴板，请先复制一个链接": "無法讀取剪貼簿，請先複製一個連結",
	暂不提示: "暫不提示",
	松手放下: "放手放下",
	"正在聚焦 {0}": "正在聚焦 {0}",
	"没有找到 http(s) 链接": "沒有找到 http(s) 連結",
	浏览器: "瀏覽器",
	"窗口太小，分屏已折叠": "視窗太小，分屏已摺疊",
	"窗口太小，分屏已折叠 · 点一下启用紧凑分屏": "視窗太小，分屏已摺疊 · 點一下啟用緊湊分屏",
	"窗口放不下，分屏已收成折叠条": "視窗放不下，分屏已收成摺疊條",
	紧凑分屏: "緊湊分屏",
	"紧凑分屏 {0}px": "緊湊分屏 {0}px",
	"聚焦 {0}": "聚焦 {0}",
	这块分屏还空着: "這塊分屏還是空的",
	"这块屏已经到最小宽度，再拖也放不下": "這塊螢幕已到最小寬度，再拖也放不下",
	退出紧凑分屏: "退出緊湊分屏",
	"退出聚焦 (Esc)": "退出聚焦 (Esc)",
	"需要 {0}px，当前 {1}px": "需要 {0}px，目前 {1}px",
	页面缩放: "頁面縮放",
	"页面缩放 · 点击还原 100%": "頁面縮放 · 點擊還原 100%",
	打开内容: "開啟內容",
	"打开内容…": "開啟內容…",
	辅助对话: "輔助對話",
	文本编辑器: "文字編輯器",
	未命名: "未命名",
	文件预览: "檔案預覽",
	文件树: "檔案樹",
	向右分屏: "向右分割",
	向下分屏: "向下分割",
	两列: "兩欄",
	两行: "兩行",
	左主右双: "左主右雙",
	四格: "四格",
	退出聚焦: "退出聚焦",
	聚焦当前屏: "聚焦目前畫面",
	恢复分屏: "恢復分割",
	收起分屏: "收合分割",
	关闭当前屏: "關閉目前畫面",
	标签操作: "標籤操作",
	移到右侧新分屏: "移到右側新分割",
	移到下方新分屏: "移到下方新分割",
	"移到分屏 {0}": "移到分割 {0}",
	关闭标签: "關閉標籤",
	合并这两块分屏: "合併這兩個分割",
	交换这两块分屏: "交換這兩個分割",
	分屏边界: "分割邊界",
	"分屏 {0}": "分割 {0}",
	拖动角新建分屏: "拖曳角落新增分割",
	调整分屏大小: "調整分割大小",
	分屏标签: "分割標籤",
	"关闭 {0}": "關閉 {0}",
	查看其他屏: "檢視其他畫面",
	悬浮浏览器: "懸浮瀏覽器",
	以悬浮窗打开: "以懸浮窗開啟",
	收回分屏: "收回分屏",
	"只有网页可以在分屏 / 全屏 / 悬浮之间切换": "只有網頁可以在分屏 / 全螢幕 / 懸浮之間切換",
	"先打开一个网页，再切换呈现形式": "先開啟一個網頁，再切換呈現形式",
	"先在分屏里打开一个网页，再切换呈现形式": "先在分屏裡開啟一個網頁，再切換呈現形式",
	关闭这个悬浮窗: "關閉這個懸浮窗",
	呈现形式: "呈現形式",
	"呈现形式：{0} · 点击切换": "呈現形式：{0} · 點擊切換",
	"呈现形式：{0} · Ctrl+Shift+M 循环": "呈現形式：{0} · Ctrl+Shift+M 循環",
	文件互传: "檔案互傳",
	收到的文件: "收到的檔案",
	打开所在文件夹: "開啟所在資料夾",
	未命名文件: "未命名檔案",
	等待对方接受: "等待對方接受",
	传输中: "傳輸中",
	直连: "直連",
	经中继: "經中繼",
	正在判定: "正在判定",
	接收: "接收",
	新: "新",
	"来自 {0}": "來自 {0}",
	"对方不在可信设备名单里，可能已被撤销授权。重新配对后再发送。": "對方不在可信裝置名單裡，可能已被撤銷授權。重新配對後再傳送。",
	"文件名不合法（空名、包含 .. 或系统保留名），换一个名字再发。": "檔名不合法（空白、包含 .. 或系統保留名），換一個名字再傳。",
	"传输参数不符合约定（块序号或块大小不对），这一次已被丢弃。": "傳輸參數不符合約定（區塊序號或大小不對），這一次已被丟棄。",
	"文件超过单文件 8 GiB 上限，请先分割再发。": "檔案超過單檔 8 GiB 上限，請先分割再傳。",
	"这次传输已经不在进行中（可能已过期或已被取消）。": "這次傳輸已經不在進行中（可能已過期或已被取消）。",
	"同时在传的文件太多，等这一批传完再发。": "同時在傳的檔案太多，等這一批傳完再傳。",
	"写盘失败：对方磁盘已满，或接收目录不可写。": "寫入失敗：對方磁碟已滿，或接收目錄不可寫。",
	"收发字节数与约定不一致，文件不完整，已丢弃。": "收發位元組數與約定不一致，檔案不完整，已丟棄。",
	"长时间没有新数据，传输已中断。": "長時間沒有新資料，傳輸已中斷。",
	"传输已取消。": "傳輸已取消。",
	"对方拒绝了这次传输。": "對方拒絕了這次傳輸。",
	"传输出错，稍后可以重试。": "傳輸出錯，稍後可以重試。",
	"这条记录没有落盘路径。": "這筆記錄沒有落盤路徑。",
	"还没有传输记录。在文件上点「发送到设备」就能开始。": "還沒有傳輸記錄。在檔案上點「傳送到裝置」就能開始。",
	"还没收到过文件。对端发过来的文件会出现在这里。": "還沒收到過檔案。對方傳過來的檔案會出現在這裡。",
	"这次发送不是本窗口发起的，重新从文件那里再发一次。": "這次傳送不是本視窗發起的，重新從檔案那裡再傳一次。",
	"未配对 · 先在这台设备上扫码配对": "未配對 · 先在這台裝置上掃碼配對",
	"离线 · 打开对方设备上的远程连接后再发": "離線 · 開啟對方裝置上的遠端連線後再傳",
	"在线 · {0}": "線上 · {0}",
	"没有选中文件。": "沒有選取檔案。",
	"只支持发送本机文件，这个路径在本机打不开。": "只支援傳送本機檔案，這個路徑在本機打不開。",
	"文件超过单文件 8 GiB 上限，请先分割。": "檔案超過單檔 8 GiB 上限，請先分割。",
	"还没有可选设备。": "還沒有可選裝置。",
	"这台设备还没配对，不能接收文件。": "這台裝置還沒配對，不能接收檔案。",
	"这台设备当前离线，等它连上再发。": "這台裝置目前離線，等它連上再傳。",
	"文件较大，传输期间保持两台设备都在线。": "檔案較大，傳輸期間保持兩台裝置都在線上。",
	"这次走中继，速度会慢一些。": "這次走中繼，速度會慢一些。",
	发送到设备: "傳送到裝置",
	选择一台设备: "選擇一台裝置",
	无法发送: "無法傳送",
	"这台电脑上还没有配对的设备。先在「设备连接」里配对。": "這台電腦上還沒有配對的裝置。先在「裝置連線」裡配對。",
	"发送没有开始：{0}": "傳送沒有開始：{0}",
	"发送没有开始。": "傳送沒有開始。",
	"正在读取设备…": "正在讀取裝置…",
	"发送需要在桌面应用里使用。": "傳送需要在桌面應用程式裡使用。",
	"这台设备没有地址票，先在「设备连接」里重新扫码配对。": "這台裝置沒有位址票，先在「裝置連線」裡重新掃碼配對。",
	"发送中：{0}": "傳送中：{0}",
	"这个语言暂时不支持翻译：{0}": "這個語言暫時不支援翻譯：{0}",
	"目标语言不能选「自动检测」。": "目標語言不能選「自動偵測」。",
	"原文和目标语言相同，不需要翻译。": "原文和目標語言相同，不需要翻譯。",
	"这块区域里没有可翻译的文字。": "這塊區域裡沒有可翻譯的文字。",
	"这台机器上还没有可用的文本模型。先在「设置 → 模型」里加一个，再回来翻译。": "這台電腦上還沒有可用的文字模型。先在「設定 → 模型」裡加一個，再回來翻譯。",
	"读不到模型目录：{0}": "讀不到模型目錄：{0}",
	后端没有返回这次调用的编号: "後端沒有回傳這次呼叫的編號",
	"模型没有返回译文，可以换一个模型再试。": "模型沒有回傳譯文，可以換一個模型再試。",
	"这次翻译失败了，可以换一个模型再试。": "這次翻譯失敗了，可以換一個模型再試。",
	"翻译等待超时（{0} 秒）：模型一直没返回结果。": "翻譯等待逾時（{0} 秒）：模型一直沒有回傳結果。",
	"翻译需要在桌面应用里运行。": "翻譯需要在桌面應用程式裡執行。",
	原文语言: "原文語言",
	目标语言: "目標語言",
	"正在翻译…": "正在翻譯…",
	"用 {0} 翻译 · 译文属于不可信内容": "用 {0} 翻譯 · 譯文屬於不可信內容",
	译文属于不可信内容: "譯文屬於不可信內容",
	填入说明: "填入說明",
	"复制没成功：点一下下面这段译文全选，按 Ctrl+C 复制": "複製沒成功：點一下下面這段譯文全選，按 Ctrl+C 複製",
	"模型返回的行数和原文对不上，逐行对照暂时不可用。": "模型回傳的行數和原文對不上，逐行對照暫時不可用。",
	自动检测: "自動偵測",
	简体中文: "簡體中文",
	繁體中文: "繁體中文",
	English: "英語",
	日本語: "日語",
	한국어: "韓語",
	"已开始发送：{0}": "已開始傳送：{0}",
	切换工作区布局: "切換工作區版面",
	切换到别的子代理: "切換到其他子代理",
	还没有其他子代理: "還沒有其他子代理",
	切换主内容: "切換主內容",
	内容类型: "內容類型",
	打开方式: "開啟方式",
	设为主区: "設為主區",
	打开为浮层: "開啟為浮層",
	固定到工作区: "固定到工作區",
	已打开的内容: "已開啟的內容",
	主内容: "主內容",
	固定: "固定",
	"固定到这里？": "固定在這裡？",
	"解除固定（恢复浮层）": "解除固定（恢復浮層）",
	"固定为分屏区域…": "固定為分屏區域…",
	"Agent 对话": "Agent 對話",
	在主区打开浏览器: "在主區打開瀏覽器",
	在主区打开资料库: "在主區打開資料庫",
	早上好: "早安",
	下午好: "午安",
	晚上好: "晚安",
	"输入网址开始，或者把想查的东西写在这里": "輸入網址開始，或把想查的東西寫在這裡",
	搜索或输入网址: "搜尋或輸入網址",
	隐藏问候语: "隱藏問候語",
	网页: "網頁",
	回到输入栏: "回到輸入欄",
	打开分屏文件树: "開啟分屏檔案樹",
	打开资料库页面: "開啟資料庫頁面",
	"上一个网页还在打开，稍等一下再试": "上一個網頁還在開啟，稍等一下再試",
	"这块分屏还没有空间显示网页：把窗口拉宽或把分屏拉大，网页就会在这里打开": "這塊分屏還沒有空間顯示網頁：把視窗拉寬或把分屏拉大，網頁就會在這裡開啟",
	"打开网页超时（15 秒没有回应）": "開啟網頁逾時（15 秒沒有回應）",
	置顶此窗口: "置頂此視窗",
	"收起窗口（内容不丢失）": "收起視窗（內容不遺失）",
	"收起的窗口 ({0})": "收起的視窗 ({0})",
	与主区互换: "與主區互換",
	"关闭浮层（内容保留）": "關閉浮層（內容保留）",
	"无法固定：窗口放不下": "無法固定：視窗放不下",
	"无法固定：分屏数量已达上限": "無法固定：分屏數量已達上限",
	拖动调整大小: "拖曳調整大小",
	首页设置: "首頁設定",
	问候语: "問候語",
	"Browser 应用": "Browser 應用程式",
	快捷入口: "快捷入口",
	隐藏快捷入口: "隱藏快捷入口",
	后退: "後退",
	前进: "前進",
	停止加载: "停止載入",
	网页地址: "網頁位址",
	更多: "更多",
	"更多 · 当前会话 {0}": "更多 · 目前工作階段 {0}",
	页面: "頁面",
	页内查找: "頁內尋找",
	缩小: "縮小",
	"页面缩放 {0}": "頁面縮放 {0}",
	"点击还原 100% · Ctrl+0": "點擊還原 100% · Ctrl+0",
	放大: "放大",
	用默认浏览器打开: "用預設瀏覽器開啟",
	交给系统里的浏览器: "交給系統的瀏覽器",
	清理该站点数据: "清理該站點資料",
	"Cookie、localStorage、IndexedDB、Service Worker；缓存不动": "Cookie、localStorage、IndexedDB、Service Worker；快取不動",
	还没有可清理的站点: "還沒有可清理的站點",
	清除证书放行记忆: "清除憑證放行記憶",
	"「继续访问」在本会话内会被记住，这里可以立刻失效": "「繼續存取」在本工作階段內會被記住，這裡可以立刻失效",
	还没有需要放行的站点: "還沒有需要放行的站點",
	标签: "分頁",
	新建标签: "新增分頁",
	在同一块分屏里开一个新标签: "在同一塊分屏裡開一個新分頁",
	这块浏览器不支持新建标签: "這塊瀏覽器不支援新增分頁",
	临时会话标签: "臨時工作階段分頁",
	"关掉即清空，不留站点数据": "關掉即清空，不留站點資料",
	临时会话在本版本不可用: "臨時工作階段在本版本不可用",
	恢复关闭的标签: "恢復關閉的分頁",
	"呈现 · {0}": "呈現 · {0}",
	分屏: "分屏",
	当前: "目前",
	"与对话并存，比例可拖": "與對話並存，比例可拖",
	聚焦全屏: "聚焦全螢幕",
	"内容铺满，对话退成窄条 · Ctrl+Shift+F，Esc 退出": "內容鋪滿，對話退成窄條 · Ctrl+Shift+F，Esc 離開",
	悬浮窗: "浮動視窗",
	"可拖可缩的小窗，不动当前布局 · Ctrl+Shift+M 循环 · Ctrl+Shift+D 置底": "可拖可縮的小窗，不動目前版面 · Ctrl+Shift+M 循環 · Ctrl+Shift+D 置底",
	收起对话: "收起對話",
	展开对话: "展開對話",
	"全屏时对话退成窄条，这里让它长高一点": "全螢幕時對話退成窄條，這裡讓它長高一點",
	下载: "下載",
	下载列表: "下載清單",
	收起下载列表: "收起下載清單",
	诊断: "診斷",
	检查越权通道: "檢查越權通道",
	"验证网页拿不到 Tauri 接口（仅开发版）": "驗證網頁拿不到 Tauri 介面（僅開發版）",
	还没有网页: "還沒有網頁",
	菜单打开时网页暂时让位: "選單開啟時網頁暫時讓位",
	切换运行模式: "切換執行模式",
	"配对后，手机可以接手这台电脑上的会话。": "配對後，手機可以接手這台電腦上的對話。",
	有设备等待确认配对: "有裝置正在等待確認配對",
	待确认设备: "待確認裝置",
	"用 Sunday M 扫码后在这台电脑上确认配对。二维码 5 分钟内有效，每张仅供一台设备申请。": "用 Sunday M 掃碼後，在這台電腦上確認配對。QR 碼有效期限為 5 分鐘，每張僅供一台裝置申請。",
	"相机对不上焦时，复制配对码发到手机上粘贴也能连。": "相機對不上焦時，複製配對碼傳到手機上貼上也能連。",
	"二维码生成失败。可以重试，或复制配对码。": "無法產生 QR 碼。你可以重試或複製配對碼。",
	"复制失败，请手动选中配对码。": "複製失敗，請手動選取配對碼。",
	复制配对码: "複製配對碼",
	停止本次远程访问: "停止本次遠端存取",
	启动时自动开启远程访问: "啟動時自動開啟遠端存取",
	"二维码 {0} 秒后失效": "QR 碼將於 {0} 秒後失效",
	"二维码已过期，请重新生成": "QR 碼已過期，請重新產生",
	生成配对二维码: "產生配對 QR 碼",
	重新生成: "重新產生",
	文档列表读取失败: "文件清單讀取失敗",
	没有随包文档: "沒有隨附文件",
	"这个版本没有随包文档。": "這個版本沒有隨附文件。",
	"Wiki 是随安装包分发的只读文档；重装或更新后再看。": "Wiki 是隨安裝包分發的唯讀文件；重新安裝或更新後再看。",
	进入方案: "進入方案",
	"所有项目的方案都在这里 — 选一个项目进去看。": "所有專案的方案都在這裡 — 選一個專案進去看。",
	"还没有项目 — 先建一个项目，方案会写进它的「方案」文件夹。": "還沒有專案 — 先建立一個專案，方案會寫進它的「方案」資料夾。",
	先进入一个项目的方案: "先進入一個專案的方案",
	搜索位置: "搜尋位置",
	"全局与各项目的记忆都在这里 — 选一个位置进去看。": "全域與各專案的記憶都在這裡 — 選一個位置進去看。",
	打开全局记忆: "開啟全域記憶",
	先进入一个位置: "先進入一個位置",
	"还没有项目 — 先建一个项目，资料库会把文件归到它下面。": "還沒有專案 — 先建立一個專案，資料庫會把檔案歸到它下面。",
	"专题 · {0}": "專題 · {0}",
	未分类: "未分類",
	设计状态: "設計狀態",
	草案: "草案",
	生效: "生效",
	已归档: "已封存",
	已废弃: "已廢棄",
	实施状态: "實施狀態",
	未实施: "未實施",
	实施中: "實施中",
	待验收: "待驗收",
	已验收: "已驗收",
	专题: "專題",
	保存信息: "儲存資訊",
	复制全文: "複製全文",
	全部专题: "全部專題",
	实施: "實施",
	排序: "排序",
	最近修改: "最近修改",
	"类型（可选）": "類型（選填）",
	"未分类 — 先写内容，之后再定": "未分類 — 先寫內容，之後再定",
	"PRD · 产品需求文档": "PRD · 產品需求文件",
	"SPEC · 技术规范": "SPEC · 技術規範",
	"DESIGN · 设计方案": "DESIGN · 設計方案",
	"RESEARCH · 调研方案": "RESEARCH · 調研方案",
	"EXP · 实验方案": "EXP · 實驗方案",
	"PLAN · 实施方案": "PLAN · 實施方案",
	"AUDIT · 审查方案": "AUDIT · 審查方案",
	"REPORT · 结果报告": "REPORT · 結果報告",
	"ARCH · 架构设计": "ARCH · 架構設計",
	"ADR · 架构决策记录": "ADR · 架構決策記錄",
	"RFC · 提案与讨论": "RFC · 提案與討論",
	"POC · 概念验证": "POC · 概念驗證",
	"TEST · 测试方案": "TEST · 測試方案",
	"MIG · 迁移方案": "MIG · 遷移方案",
	"SOP · 标准操作流程": "SOP · 標準操作流程",
	"RCA · 根因分析": "RCA · 根因分析",
	讨论: "討論",
	"和助手讨论这份方案的目标、范围与前提": "與助手討論這份方案的目標、範圍與前提",
	审查: "審查",
	请助手审查方案的合理性与可行性: "請助手審查方案的合理性與可行性",
	修订: "修訂",
	"按新想法修订这份方案，不重复创建": "按新想法修訂這份方案，不重複建立",
	"按这份方案开工，在新会话里推进": "按這份方案開工，在新工作階段推進",
	检查落实情况: "檢查落實情況",
	对照方案核对实际做到了哪一步: "對照方案核對實際做到了哪一步",
	"与 Agent 讨论": "與 Agent 討論",
	审查方案: "審查方案",
	"围绕它的目标、范围、约束与未答问题和我讨论；没定的事先问，不要替我拍板。": "圍繞它的目標、範圍、約束與未答問題和我討論；沒定的事先問，不要替我拍板。",
	"审查它的目标、范围、约束与可执行性，指出遗漏、矛盾与过度设计；有问题写回方案或同专题的审查记录，不只给口头评价。": "審查它的目標、範圍、約束與可執行性，指出遺漏、矛盾與過度設計；有問題寫回方案或同專題的審查記錄，不只給口頭評價。",
	"按我这次的要求修订它：只改要求的部分，其余保持原样；有冲突的地方一并修正并告诉我。": "按我這次的要求修訂它：只改要求的部分，其餘保持原樣；有衝突的地方一併修正並告訴我。",
	"对照它核实实际落实情况：检查文件、测试与运行结果，逐条给出 PASS / PARTIAL / FAIL / UNVERIFIED / BLOCKED 和证据；没有证据的不算完成。": "對照它核實實際落實情況：檢查檔案、測試與執行結果，逐條給出 PASS / PARTIAL / FAIL / UNVERIFIED / BLOCKED 和證據；沒有證據的不算完成。",
	"先用 read_file 读回这份方案（{0}）。": "先用 read_file 讀回這份方案（{0}）。",
	"先用 read_file 读回这份方案，它属于项目「{0}」，存放在 {1}（当前项目之外，读取需要先申请访问批准）。": "先用 read_file 讀回這份方案，它屬於專案「{0}」，存放在 {1}（目前專案之外，讀取需要先申請存取核准）。",
	"对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。": "對照倉庫現狀核對需求與步驟，有出入的地方先記下結論並更新方案檔案；然後按 execute-plan 的流程把目標與步驟裝進目前工作階段的清單，再逐步開工。",
	"处理方案《{0}》。": "處理方案《{0}》。",
	"方案文件的修改写回它原来的位置，不要另建一份。": "方案檔案的修改寫回它原來的位置，不要另建一份。",
	当前环境不支持选择文件: "目前環境不支援選擇檔案",
	全局搜索: "全域搜尋",
	返回设置: "返回設定",
	配对码: "配對碼",
	粘贴长码: "貼上長碼",
	配对长码: "配對長碼",
	还没有项目: "還沒有專案",
	"项目保存工作目录、会话和运行配置。": "專案會保存工作目錄、對話與執行設定。",
	"在手机或平板上使用这台电脑。新设备只需配对一次。": "在手機或平板上使用這台電腦。新裝置只需配對一次。",
	添加设备: "新增裝置",
	"暂时无法生成二维码：{0}": "暫時無法產生二維碼：{0}",
	二维码已过期: "二維碼已過期",
	"只确认你刚才操作的设备。": "只確認你剛才操作的裝置。",
	新设备: "新裝置",
	"设备标识 {0}": "裝置識別碼 {0}",
	"用 Sunday M 扫码，再回到这里确认设备。": "用 Sunday M 掃碼，再回到這裡確認裝置。",
	"正在绘制二维码…": "正在繪製二維碼…",
	"二维码生成失败。可重试，或使用配对码。": "二維碼產生失敗。可重試，或使用配對碼。",
	查看配对码: "查看配對碼",
	"{0} 已连接。": "{0} 已連線。",
	"已确认 {0}，它会自动连接。": "已確認 {0}，它會自動連線。",
	"已拒绝 {0}。如果是你的设备，请生成新码。": "已拒絕 {0}。如果是你的裝置，請產生新碼。",
	"正在更新配对码…": "正在更新配對碼…",
	"打开手机或平板上的 Sunday M，准备扫码。": "開啟手機或平板上的 Sunday M，準備掃碼。",
	重新生成二维码: "重新產生二維碼",
	更多连接选项: "更多連線選項",
	刷新状态: "重新整理狀態",
	"没有收到配对码，请重试。": "沒有收到配對碼，請重試。",
	"无法处理这条配对申请，请刷新后重试。": "無法處理這項配對申請，請重新整理後再試。",
	配对完成: "配對完成",
	"仅向可信设备出示，配对后此码失效": "僅向信任的裝置出示，配對後此碼失效",
	出示我的配对码: "出示我的配對碼",
	只与可信设备配对: "只與信任的裝置配對",
	"在另一台设备上打开 Sunday，扫码连接这台电脑。": "在另一台裝置上開啟 Sunday，掃碼連接這台電腦。",
	"在哪里找到配对码？": "在哪裡找到配對碼？",
	"在电脑上出示，手机或平板扫码": "在電腦上出示，手機或平板掃碼",
	"在电脑的 Sunday 里打开「我的配对码」": "在電腦的 Sunday 裡開啟「我的配對碼」",
	"在电脑的「设备连接」里，点本机卡片上的「连接此设备」。": "在電腦的「裝置連線」裡，點選本機卡片上的「連接此裝置」。",
	我的配对码: "我的配對碼",
	或输入对方的配对码: "或輸入對方的配對碼",
	扫码配对: "掃碼配對",
	放大二维码: "放大 QR 碼",
	查看电脑配对码: "查看電腦配對碼",
	"用手机或平板扫码，或复制完整配对码到另一台设备，再在出码电脑上确认。": "用手機或平板掃碼，或複製完整配對碼到另一台裝置，再於顯示配對碼的電腦上確認。",
	电脑配对码: "電腦配對碼",
	粘贴完整配对码: "貼上完整配對碼",
	设备配对: "裝置配對",
	"请用另一台设备扫码，或复制下方配对码": "請用另一台裝置掃碼，或複製下方配對碼",
	"请输入电脑上显示的完整配对码。": "請輸入電腦上顯示的完整配對碼。",
	这台电脑: "這台電腦",
	连接其他设备: "連接其他裝置",
	配对: "配對",
	配对帮助: "配對說明",
	"等待确认超时，请重新配对。": "等待確認逾時，請重新配對。",
	"正在打开相机…": "正在開啟相機…",
	用刚才的配对码重试: "用剛才的配對碼重試",
	"二维码生成失败。请重试，或使用配对码。": "無法產生 QR 碼。請重試，或使用配對碼。",
	回到此窗口查看二维码: "返回此視窗查看 QR 碼",
	"当前版本不能代这台设备取码。请在该设备上打开「设备连接」。": "目前版本無法代這台裝置取碼。請在該裝置上開啟「裝置連線」。",
	显示配对码: "顯示配對碼",
	"正在准备二维码…": "正在準備 QR 碼…",
	重置配对码: "重設配對碼",
	连接此设备: "連接此裝置",
	设备连接: "裝置連線",
	重新读取: "重新讀取",
	"配对码已更新，请再点一次复制。": "配對碼已更新，請再點一次複製。",
	"正在读取配对码…": "正在讀取配對碼…",
	"复制失败，请手动选择配对码。": "複製失敗，請手動選取配對碼。",
	"这台电脑暂无可用配对码，请先处理电脑上的配对申请。": "這台電腦暫無可用配對碼，請先處理電腦上的配對申請。",
	"这台电脑当前未连接，无法读取它的配对码。": "目前未連上這台電腦，無法讀取其配對碼。",
	"无法读取这台电脑的配对码，请确认电脑端支持此功能。": "無法讀取這台電腦的配對碼，請確認電腦端支援此功能。",
	"正在使用另一台电脑，请切换后再读取配对码。": "正在使用另一台電腦，請切換後再讀取配對碼。",
	其他设备: "其他裝置",
	这台手机: "這台手機",
	还没有其他已配对设备: "還沒有其他已配對裝置",
	"在对方电脑上打开「我的配对码」": "在對方電腦上開啟「我的配對碼」",
	"在对方电脑的 Sunday 中，点本机卡片上的「我的配对码」。": "在對方電腦的 Sunday 中，點選本機卡片上的「我的配對碼」。",
	本机更多操作: "本機更多操作",
	修改密码: "變更密碼",
	远程桌面: "遠端桌面",
	文件传输: "檔案傳輸",
	已配对: "已配對",
	"已配对 · 远控密码已就绪": "已配對 · 遠端控制密碼已設定",
	"已配对 · 当前连接": "已配對 · 目前連線",
	"已配对 · 已连接": "已配對 · 已連線",
	"已配对 · 当前使用": "已配對 · 目前使用",
	撤销配对: "取消配對",
	本机设备: "本機",
	当前使用: "目前使用",
	正在使用其他设备: "正在使用其他裝置",
	切到本机: "切換至本機",
	切换工作设备: "切換工作裝置",
	后台保持连接: "在背景保持連線",
	"开启后会显示一条低优先级通知，减少系统在后台把连接挂起。": "開啟後會顯示低優先順序通知，降低背景連線被系統暫停的機率。",
	"选择在哪里工作：这台手机，或一台配对过的电脑。": "選擇要在這台手機或已配對的電腦上工作。",
	更多操作: "更多操作",
	断开: "中斷連線",
	只撤回远控: "僅撤銷遠端控制",
	剪贴板: "剪貼簿",
	允许此设备同步剪贴板: "允許此裝置同步剪貼簿",
	查看密码: "檢視密碼",
	等待手机配对: "等候手機配對",
	等待连接密码就绪: "正在準備連線密碼",
	允许连接本机: "允許連接本機",
	本机已停止接受连接: "本機已停止接受連線",
	允许其他设备连接本机: "允許其他裝置連接本機",
	"启动 Sunday 时自动允许连接本机": "啟動 Sunday 時自動允許連接本機",
	"停止接受连接？已连接本机的设备会断开，正在接收的文件会中断。配对和启动设置不变。": "停止接受連線？已連接本機的裝置將會中斷，正在接收的檔案也會中止。配對和啟動設定不變。",
	本机配对码: "本機配對碼",
	输入对方配对码: "輸入對方配對碼",
	允许连接本机并显示配对码: "允許連接本機並顯示配對碼",
	"搜索供应商、网址或模型 ID": "搜尋供應商、網址或模型 ID",
	更多供应商: "更多供應商",
	常用: "常用",
	"{0} 个模型": "{0} 個模型",
	显示更多: "顯示更多",
	"搜索模型 ID": "搜尋模型 ID",
	"以字母或数字开头，可含点、下划线和短横线，最多 128 位": "以字母或數字開頭，可含點、底線和短橫線，最多 128 位",
	已有服务: "既有服務",
	下载运行组件: "正在下載執行元件",
	正在校验并准备组件: "正在驗證並準備元件",
	检查部署方案: "檢查部署方案",
	正在加载模型: "正在載入模型",
	"Strata 正在下载或加载模型": "Strata 正在下載或載入模型",
	下载显卡引擎: "正在下載顯示卡引擎",
	准备模型文件: "正在準備模型檔案",
	正在校验本机模型: "正在驗證本機模型",
	"含约 0.9 GB 的视觉配套文件，本次只启用文本。": "含約 0.9 GB 的視覺配套檔案，本次只啟用文字。",
	正在准备: "正在準備",
	无需下载模型: "無需下載模型",
	本地服务: "本機服務",
	本地模型: "本機模型",
	此设备: "這部裝置",
	"仅预览，不会安装或启动模型。": "僅供預覽，不會安裝或啟動模型。",
	"可以先返回，任务会在后台继续。": "可先返回，工作會在背景繼續。",
	"停止将中断当前生成，保留模型文件和配置。": "停止會中斷目前的回覆，保留模型檔案與設定。",
	已在模型目录中: "已在模型目錄中",
	添加到模型目录: "加入模型目錄",
	模型来源: "模型來源",
	预计下载: "預計下載",
	磁盘可用: "磁碟可用空間",
	原文件: "原始檔案",
	"另需下载显卡引擎，大小未计入上方估算。": "另需下載顯示卡引擎，大小未計入以上估算。",
	运行组件目录: "執行元件資料夾",
	模型文件夹: "模型資料夾",
	重新选择: "重新選擇",
	下载并启动: "下載並啟動",
	启动: "啟動",
	可用空间不足: "可用空間不足",
	"用显卡和内存协同推理。先看下载量，再决定是否启动。": "結合顯示卡和記憶體進行推論。先查看下載量，再決定是否啟動。",
	模型版本: "模型版本",
	"检查不下载模型。缺少 Strata 组件时需下载约 64 MB。": "檢查不會下載模型。缺少 Strata 元件時需下載約 64 MB。",
	查看部署计划: "查看部署計畫",
	"直接读取本机 GGUF，不复制原文件。请选择可信来源的模型。": "直接讀取本機 GGUF，不複製原始檔案。請選擇可信來源的模型。",
	运行方式: "執行方式",
	"首次启动需下载运行组件。": "第一次啟動需下載執行元件。",
	"选择 GGUF": "選擇 GGUF",
	连接正在运行的服务: "連接執行中的服務",
	"仅查询本机的模型列表。请确认服务可信，模型实际在本地运行。": "僅查詢本機模型清單。請確認服務可信，且模型確實在本機執行。",
	检测模型: "偵測模型",
	"仅添加所选型号，不切换当前对话。": "僅加入所選型號，不切換目前對話。",
	最近运行: "最近執行",
	准备启动: "準備啟動",
	已添加本地模型: "已加入本機模型",
	管理本地模型: "管理本機模型",
	无需填写: "無需填寫",
	保存失败: "儲存失敗",
	"选择已有账号的服务，或在这台电脑上运行模型。": "連接已有帳號的服務，或在這台電腦上執行模型。",
	供应商与模型: "供應商與模型",
	调用台: "呼叫台",
	模型与供应商视图: "模型與供應商檢視",
	"服务的模型列表已改变，请重新检测。": "服務的模型清單已變更，請重新偵測。",
	部署千问: "部署千問",
	"导入 GGUF": "匯入 GGUF",
	连接服务: "連接服務",
	可用显存: "可用顯示記憶體",
	可用内存: "可用記憶體",
	工具调用通过: "工具呼叫通過",
	正在验证工具调用: "正在驗證工具呼叫",
	"未通过工具测试，仍可用于对话。": "未通過工具測試，仍可用於對話。",
	"检测未完成，请稍后重试。": "檢測未完成，請稍後重試。",
	"用于 Agent": "用於 Agent",
	"添加后，在对话的模型列表中选择它。不会替换当前模型。": "新增後，在對話的模型列表中選取它。不會替換目前的模型。",
	"占用更小，适合先在这台电脑上试用。": "佔用更小，適合先在這台電腦上試用。",
	"使用更高精度的权重，需要更多空间。": "使用更高精度的權重，需要更多空間。",
	未获取到设备信息: "未取得裝置資訊",
	更改: "變更",
	"目录不可用，请重新选择。": "目錄無法使用，請重新選擇。",
	"更改目录不会移动已有模型。": "變更目錄不會移動已有模型。",
	"Agent 工具调用": "Agent 工具呼叫",
	"用随机样本验证模型能否调用工具并读回结果，不读取你的文件。": "用隨機樣本驗證模型能否呼叫工具並讀回結果，不讀取你的檔案。",
	重新检测: "重新檢測",
	验证工具调用: "驗證工具呼叫",
	"加入模型目录后即可在 Agent 对话中选择。是否能使用工具取决于模型。": "加入模型目錄後即可在 Agent 對話中選取。是否能使用工具取決於模型。",
	"无法连接 Hugging Face 时，可优先使用 hf-mirror.com 镜像。": "無法連接 Hugging Face 時，可優先使用 hf-mirror.com 鏡像。",
	优先使用镜像: "優先使用鏡像",
	"此模型已停用。请先在模型目录中启用，再到对话里选择。": "此模型已停用。請先在模型目錄中啟用，再到對話裡選取。",
	"在对话的模型列表中选择此模型即可。": "在對話的模型列表中選取此模型即可。",
	不使用: "不使用",
	"仅用 CPU": "僅用 CPU",
	"估计为 SSD": "估計為 SSD",
	"使用 hf-mirror.com 镜像": "使用 hf-mirror.com 鏡像",
	"可用内存或系统提交额度不足，请先关闭闲置应用。": "可用記憶體或系統認可額度不足，請先關閉閒置應用程式。",
	含运行组件: "含執行元件",
	层数: "層數",
	"已有同名文件或目录异常，请更改文件夹。": "已有同名檔案或目錄異常，請更改資料夾。",
	"当前显示本地清单，可切回 Hugging Face 重试。": "目前顯示本機清單，可切回 Hugging Face 重試。",
	"当前显示本地清单，可切换到 hf-mirror.com 重试。": "目前顯示本機清單，可切換到 hf-mirror.com 重試。",
	"按固定版本下载。实际占用与驱动和输入长度有关。": "下載固定版本。實際用量取決於驅動程式和輸入長度。",
	无法访问: "無法存取",
	"无法读取内存余量，请刷新后重新检查。": "無法讀取剩餘記憶體，請重新整理後再檢查。",
	智能推荐: "智慧推薦",
	暂不适合: "暫不適合",
	未连接: "未連線",
	本机已有: "本機已有",
	"本机已有文件，启动前重新校验。": "本機已有檔案，啟動前重新驗證。",
	本机推荐: "本機推薦",
	"机械硬盘可以使用，改用 SSD 可缩短加载时间。": "機械硬碟可以使用，改用 SSD 可縮短載入時間。",
	查看更多: "查看更多",
	模型大小: "模型大小",
	"模型磁盘空间不足，请更改文件夹。": "模型磁碟空間不足，請更改資料夾。",
	正在下载并校验模型: "正在下載並驗證模型",
	正在连接: "正在連線",
	版本已核对: "版本已核對",
	筛选模型: "篩選模型",
	线程: "執行緒",
	编程: "程式設計",
	请求受限: "請求受限",
	轻量: "輕量",
	"运行组件或临时目录所在磁盘空间不足。": "執行元件或暫存目錄所在磁碟的空間不足。",
	适合本机: "適合本機",
	预计内存: "預估記憶體",
	预计新增磁盘占用: "預估新增磁碟用量",
	预计显存: "預估顯示記憶體",
	"内存按完整权重留量，另为驱动保留至少 1 GiB 显存。": "記憶體以完整權重預留，另為驅動程式保留至少 1 GiB 顯示記憶體。",
	"推荐基于当前可用资源。实际兼容性以启动结果为准。": "推薦基於當前可用資源。實際相容性以啟動結果為準。",
	使用镜像: "使用鏡像",
	完成听写: "完成聽寫",
	语音输入: "語音輸入",
	轻量中文: "輕量中文",
	中英混说: "中英混說",
	"请允许 Sunday 使用麦克风后重试。": "請允許 Sunday 使用麥克風後重試。",
	"没有找到麦克风，请连接后重试。": "沒有找到麥克風，請連接後重試。",
	"此版本暂不支持本地听写。": "此版本暫不支援本機聽寫。",
	"麦克风不可用，请检查设备后重试。": "麥克風無法使用，請檢查裝置後重試。",
	"下载中断，请检查网络或 Sunday 代理设置。": "下載中斷，請檢查網路或 Sunday 代理設定。",
	"无法保存语音包，请检查磁盘空间和写入权限。": "無法儲存語音包，請檢查磁碟空間和寫入權限。",
	"语音包校验失败，请重新下载。": "語音包驗證失敗，請重新下載。",
	"没有听清，请靠近麦克风再试一次。": "沒有聽清，請靠近麥克風再試一次。",
	"本机识别超时，请稍后重试。": "本機辨識逾時，請稍後重試。",
	"无法启动本地听写，请重试。": "無法啟動本機聽寫，請重試。",
	"请帮我整理今天的会议记录。": "請幫我整理今天的會議記錄。",
	"语音输入 · 右键管理语音包": "語音輸入 · 右鍵管理語音包",
	本地听写: "本機聽寫",
	正在连接麦克风: "正在連接麥克風",
	正在听写: "正在聽寫",
	正在整理文字: "正在整理文字",
	取消听写: "取消聽寫",
	"下载后可离线听写。只在本机识别，不保存录音。": "下載後可離線聽寫。只在本機辨識，不儲存錄音。",
	"普通话 · 低占用": "普通話 · 低佔用",
	"中文与英文 · 自动标点": "中文與英文 · 自動標點",
	开始听写: "開始聽寫",
	下载进度: "下載進度",
	关闭面板后可继续下载: "關閉面板後可繼續下載",
	"说完点完成，文字会放进输入框，不会自动发送。": "說完點完成，文字會放進輸入框，不會自動傳送。",
	"正在加载语音包，可以直接说话。": "正在載入語音包，可以直接說話。",
	连续语音: "連續語音",
	"自动分段，文字保存在本机，不保存录音。": "自動分段，文字儲存在本機，不儲存錄音。",
	"无法在本机保存语音文字，请检查磁盘空间和写入权限。": "無法在本機儲存語音文字，請檢查磁碟空間和寫入權限。",
	"每轮自动分段，只留在本地。": "每輪自動分段，只留在本機。",
	下载连续语音组件: "下載連續語音元件",
	正在听你说: "正在聽你說",
	"说完停一下，即可开始下一句。点完成会写入草稿。": "說完停一下，就可以開始下一句。點選完成會寫入草稿。",
	保留已完成的文字: "保留已完成的文字",
	语音设置: "語音設定",
	语音识别: "語音辨識",
	语音播报: "語音播報",
	"下载语音模块，在本机听写和播报。也可以稍后在设置里下载。": "下載語音模組，在本機聽寫和播報。也可以稍後在設定中下載。",
	"下一步：语音": "下一步：語音",
	"把麦克风里的话转成文字。": "把麥克風收到的話轉成文字。",
	"用 sunday 的声音读出回复。": "用 sunday 的聲音讀出回覆。",
	"此设备不支持此语音模块。": "此裝置不支援這個語音模組。",
	"正在启动下载…": "正在啟動下載…",
	正在后台准备语音模块: "正在背景準備語音模組",
	另一项下载正在进行: "另一項下載正在進行",
	"正在检查下载状态…": "正在檢查下載狀態…",
	"暂时无法准备语音模块，请重试。": "暫時無法準備語音模組，請重試。",
	"下载{module}": "下載{module}",
	示例语音: "示範語音",
	"你好，欢迎来到 sunday": "你好，歡迎來到 sunday",
	"示例语音暂不可用。": "示範語音暫時無法播放。",
	"随应用附带，无需下载模型。": "隨應用程式提供，無需下載模型。",
	"离开这里，下载也会继续。可在设置的语音页面查看进度。": "離開這裡，下載仍會繼續。可在設定的語音頁面查看進度。",
	"下载被拒绝，请检查权限后重试。": "下載遭拒，請檢查權限後重試。",
	"无法读取语音下载状态，请重试。": "無法讀取語音下載狀態，請重試。",
	"约 {size} 下载量": "約 {size} 下載量",
	下载大小待确认: "下載大小待確認",
	"已下载 {received} / {total}": "已下載 {received} / {total}",
	"已缓存，无需下载": "已快取，無需下載",
	"安装{module}": "安裝{module}",
	"共享模型 {size}，CUDA 运行组件待定": "共用模型 {size}，CUDA 執行元件大小待定",
	应用与组件: "應用程式與元件",
	"下载在后台继续，随时回来查看。": "下載會在背景繼續，隨時回來查看。",
	"{count} 个任务进行中": "{count} 個工作進行中",
	语音能力与应用更新: "語音模組與應用程式更新",
	文件下载: "檔案下載",
	链接与浏览器文件: "連結與瀏覽器檔案",
	"粘贴下载链接，或拖到这里": "貼上下載連結，或拖曳到這裡",
	"进行中 {count}": "進行中 {count}",
	"已完成 {count}": "已完成 {count}",
	筛选文件下载: "篩選檔案下載",
	总速度: "總速度",
	总量待确认: "總大小待確認",
	下载设置: "下載設定",
	下载详情: "下載詳情",
	同时下载: "同時下載",
	同时下载数量: "同時下載數量",
	失败重试: "失敗重試",
	失败重试次数: "失敗重試次數",
	全局限速: "全域限速",
	全局下载限速: "全域下載限速",
	保存设置: "儲存設定",
	开始下载: "開始下載",
	下载链接: "下載連結",
	更多选项: "更多選項",
	下载默认保存位置: "下載預設儲存位置",
	自动使用链接中的文件名: "自動使用連結中的檔名",
	并行数量: "平行連線數",
	本次限速: "本次限速",
	下载限速: "下載限速",
	"SHA-256（可选）": "SHA-256（選填）",
	下载完成后自动校验: "下載完成後自動驗證",
	线路: "線路",
	下载线路: "下載線路",
	未命名下载: "未命名下載",
	双击打开文件: "按兩下開啟檔案",
	暂停下载: "暫停下載",
	继续下载: "繼續下載",
	展开下载详情: "展開下載詳情",
	收起下载详情: "收合下載詳情",
	单任务限速: "單一工作限速",
	下载速度限制: "下載速度限制",
	优先下载: "優先下載",
	校验文件: "驗證檔案",
	还没有完成的文件: "還沒有完成的檔案",
	还没有下载记录: "還沒有下載紀錄",
	当前没有进行中的文件: "目前沒有進行中的檔案",
	"完成的文件会保留在这里。": "完成的檔案會保留在這裡。",
	"粘贴链接，或从浏览器开始下载。": "貼上連結，或從瀏覽器開始下載。",
	"约 {count} 秒": "約 {count} 秒",
	"约 {count} 分钟": "約 {count} 分鐘",
	等待传输: "等待傳輸",
	"下载失败，请检查链接或稍后重试": "下載失敗，請檢查連結或稍後重試",
	正在下载: "正在下載",
	正在校验: "正在驗證",
	已是最新版本: "已是最新版本",
	安装更新: "安裝更新",
	停止: "停止",
	准备: "準備",
	不限速: "不限速",
	"自动（跟随加速）": "自動（跟隨加速）",
	直接连接: "直接連線",
	当前代理: "目前代理",
	"{count} 个": "{count} 個",
	"{count} 次": "{count} 次",
	下载失败: "下載失敗",
	待恢复: "待恢復",
	跳过这段: "跳過這段",
	停止播报: "停止播報",
	继续播报: "繼續播報",
	"暂时无法控制播报。": "暫時無法控制播報。",
	暂无可用的实时模型: "暫無可用的即時模型",
	语音与字幕: "語音與字幕",
	配置模型: "設定模型",
	字幕: "字幕",
	加入下载: "加入下載",
	已加入下载: "已加入下載",
	查看下载: "查看下載",
	返回本地模型: "返回本機模型",
	"正在提交…": "正在提交…",
	下载已暂停: "下載已暫停",
	可继续下载: "可繼續下載",
	下载完成: "下載完成",
	下载已取消: "下載已取消",
	"下载完成后继续启动。": "下載完成後繼續啟動。",
	准备并启动: "準備並啟動",
	"链接已填入，点「加入下载」": "連結已填入，按「加入下載」",
	"Tide 初版 · 256K 上限。首次下载约 26.8 GB 权重，已有文件自动复用。下载完成后继续部署。": "Tide 初版 · 256K 上限。首次下載約 26.8 GB 權重，已有檔案會自動重用。下載完成後繼續部署。",
	保留上次配置: "保留上次設定",
	切换: "切換",
	"会停止 {active}，再启动 {target}": "會停止 {active}，再啟動 {target}",
	当前模型: "目前模型",
	所选模型: "所選模型",
	切换并启动: "切換並啟動",
	未启动: "未啟動",
	切换会停止当前模型: "切換會停止目前模型",
	切换将停止当前模型: "切換將停止目前模型",
	"原模型不会重新下载。预计大小仅含缺少的模型配套；运行组件另计，本机已有文件待校验。": "原模型不會重新下載。預估大小僅含缺少的模型配套；執行元件另計，本機已有檔案待驗證。",
	"原模型不会重新下载。本机已有的文件和运行组件待校验。": "原模型不會重新下載。本機已有的檔案和執行元件待驗證。",
	已用时: "已用時",
	开始对话: "開始對話",
	当前文件: "目前檔案",
	当前阶段: "目前階段",
	"当前页面无法打开对话，请在模型目录中选择此模型。": "目前頁面無法開啟對話，請在模型目錄中選擇此模型。",
	"新会话将直接使用此模型。": "新對話將直接使用此模型。",
	最近使用: "最近使用",
	"未找到已启用的本地模型，请刷新目录后重试。": "未找到已啟用的本機模型，請重新整理目錄後重試。",
	"未能创建新会话，请重试。": "未能建立新對話，請重試。",
	未能完成: "未能完成",
	本机原文件: "本機原檔案",
	"本机已有，待校验": "本機已有，待驗證",
	本机模型: "本機模型",
	模型文件: "模型檔案",
	模型文件与已有下载保留: "保留模型檔案與既有下載",
	模型文件总进度: "模型檔案總進度",
	模型配套已在本机: "模型配套已在本機",
	模型配套文件: "模型配套檔案",
	正在下载模型: "正在下載模型",
	正在创建对话: "正在建立對話",
	正在读取设备: "正在讀取裝置資訊",
	正在选择下载来源: "正在選擇下載來源",
	"添加后开始新会话，不会替换其他会话的模型。": "新增後開始新對話，不會取代其他對話的模型。",
	添加并开始对话: "新增並開始對話",
	"继续使用上次的模型。不需要重新选择文件或配置。": "繼續使用上次的模型，不需要重新選擇檔案或設定。",
	"请先创建一个项目，再开始对话。": "請先建立一個專案，再開始對話。",
	需要下载: "需要下載",
	预计下载模型文件: "預估下載模型檔案",
	预计下载运行组件: "預估下載執行元件",
	下载明细: "下載明細",
	模型状态暂时无法刷新: "模型狀態暫時無法重新整理",
	"正在重试；此提示不代表模型已停止。": "正在重試；此提示不代表模型已停止。",
	"上次状态：运行中": "上次狀態：執行中",
	模型状态待刷新: "模型狀態待更新",
	"Easy Net · 统一下载": "Easy Net · 統一下載",
	上下文未知: "上下文未知",
	"下载、导入、发现或连接模型后，即可在这里管理。": "下載、匯入、探索或連接模型後，即可在這裡管理。",
	下载中断: "下載中斷",
	下载模型: "下載模型",
	下载状态待刷新: "下載狀態待重新整理",
	个已加载结果: "個已載入結果",
	为这台电脑推荐: "為這台電腦推薦",
	主文件: "主檔案",
	"仅从库中移除这条记录？": "僅從模型庫移除此筆記錄？",
	仅显示模型文件: "僅顯示模型檔案",
	仅移除记录: "僅移除記錄",
	你的模型库还是空的: "你的模型庫還是空的",
	使用服务: "使用服務",
	"使用本机原文件，不重复下载或复制。": "使用本機原始檔案，不重複下載或複製。",
	全部来源: "全部來源",
	全部模型: "全部模型",
	"共有配套与其他模型的文件将保留。": "共用配套及其他模型的檔案將保留。",
	准备中: "準備中",
	删除模型文件: "刪除模型檔案",
	加载更多: "載入更多",
	原位置仍有副本: "原位置仍有副本",
	"原始文件不会删除。": "原始檔案不會刪除。",
	原生上下文: "原生上下文",
	发现常用服务: "探索常用服務",
	发现模型: "探索模型",
	"在线搜索官方、社区与不同版本": "線上搜尋官方、社群及不同版本",
	"在线目录 · 官方与社区版本": "線上目錄 · 官方與社群版本",
	大小部分未知: "部分大小未知",
	导入所选: "匯入所選",
	导入模型: "匯入模型",
	"已移除记录；以下文件未能删除": "已移除記錄；以下檔案未能刪除",
	以下文件已保留: "以下檔案已保留",
	"已移动模型；原位置仍有副本": "已移動模型；原位置仍有副本",
	打开拖放区: "開啟拖放區",
	"扫描常见模型目录，也可以选择任意文件夹。": "掃描常見模型目錄，也可以選擇任意資料夾。",
	扫描本机: "掃描本機",
	"找到适合你的模型，或从已有文件与服务开始。": "找到適合你的模型，或從現有檔案與服務開始。",
	拖入模型文件或文件夹: "拖入模型檔案或資料夾",
	"接入正在运行的推理服务，无需重新下载权重。": "接入正在執行的推論服務，無需重新下載權重。",
	搜索任意模型或仓库: "搜尋任意模型或儲存庫",
	搜索文件: "搜尋檔案",
	显示所有文件: "顯示所有檔案",
	"未在常用端口发现服务，可输入端口进行检测。": "未在常用連接埠發現服務，可輸入連接埠進行偵測。",
	未找到匹配模型: "未找到符合的模型",
	未找到可导入的模型文件: "未找到可匯入的模型檔案",
	未配置引擎: "未設定引擎",
	本机服务: "本機服務",
	查找本机已有模型: "尋找本機已有模型",
	查看分支与版本: "檢視分支與版本",
	检测: "偵測",
	模型库: "模型庫",
	模型库状态待刷新: "模型庫狀態待重新整理",
	模型链接: "模型連結",
	正在扫描: "正在掃描",
	正在移动: "正在移動",
	正在移动文件: "正在移動檔案",
	正在获取: "正在取得",
	"正在获取版本与文件…": "正在取得版本與檔案…",
	正在识别: "正在辨識",
	正在读取模型库: "正在讀取模型庫",
	此来源暂不可用: "此來源暫時無法使用",
	"此模型已加入供应商，请先从供应商移除后再删除模型记录。": "此模型已加入供應商，請先從供應商移除再刪除模型記錄。",
	"永久删除此模型的文件？": "永久刪除此模型的檔案？",
	"没有符合当前硬件及 Agent 上下文要求的已验证推荐。仍可浏览所有模型。": "沒有符合目前硬體及 Agent 上下文要求的已驗證推薦。仍可瀏覽所有模型。",
	版本: "版本",
	由运行引擎或外部服务管理: "由執行引擎或外部服務管理",
	移动失败: "移動失敗",
	移动完成: "移動完成",
	移动文件: "移動檔案",
	等待实际进度: "等待實際進度",
	"管理已有模型和部署配置。": "管理已取得的模型與部署設定。",
	管理文件: "管理檔案",
	"粘贴仓库或具体文件链接，识别实际版本与文件。": "貼上儲存庫或特定檔案連結，辨識實際版本與檔案。",
	统一下载: "統一下載",
	继续: "繼續",
	获取失败: "取得失敗",
	获取完成: "取得完成",
	获取模型: "取得模型",
	"获取模型不会自动启动。运行兼容性由模型文件和实际引擎确认。": "取得模型不會自動啟動。執行相容性由模型檔案及實際引擎確認。",
	设为主文件: "設為主檔案",
	"访问此仓库可能需要平台授权。": "存取此儲存庫可能需要平台授權。",
	识别链接: "辨識連結",
	读取任务状态: "讀取任務狀態",
	进入模型库: "進入模型庫",
	连接所选模型: "連接所選模型",
	连接本机服务: "連接本機服務",
	选择扫描目录: "選擇掃描目錄",
	选择文件: "選擇檔案",
	选择文件夹: "選擇資料夾",
	选择本机模型文件或文件夹: "選擇本機模型檔案或資料夾",
	通过链接获取: "透過連結取得",
	部署配置: "部署設定",
	配套文件: "配套檔案",
	重新加入: "重新加入",
	链接下载: "連結下載",
	首选: "首選",
	运行上下文: "執行上下文",
	状态待刷新: "狀態待重新整理",
	正在加载: "正在載入",
	"请先停止当前模型，再修改部署配置。": "請先停止目前模型，再修改部署設定。",
	"推荐基于固定硬件配置。实际兼容性以启动结果为准。": "推薦基於固定硬體設定。實際相容性以啟動結果為準。",
	建议上下文: "建議上下文",
	正在执行: "正在執行",
	等待你确认: "等待你確認",
	子代理执行中: "子代理執行中",
	执行失败: "執行失敗",
	最近活动: "最近活動",
	暂无消息: "暫無訊息",
	正在发送: "正在傳送",
	发送失败: "傳送失敗",
	接收结果待确认: "接收結果待確認",
	确认接收结果: "確認接收結果",
	重新编辑: "重新編輯",
	"1 个附件": "1 個附件",
	"{0} 个附件": "{0} 個附件",
	成功: "成功",
	正在工作中: "正在工作中",
	正在输入中: "正在輸入中",
	空闲中: "閒置中",
	电脑离线: "電腦離線",
	delegationBoard: "任務清單",
	delegationEmpty: "暫無委派",
	delegationUnavailable: "暫時無法取得任務狀態",
	delegationLoading: "正在取得任務",
	delegationRefresh: "重新整理",
	delegationClose: "關閉",
	delegationMore: "載入更多",
	delegationStageComplete: "階段完成",
	delegationOutcomePending: "待確認成果",
	delegationViewTask: "查看任務",
	delegationComplete: "已完成",
	delegationFailed: "失敗",
	delegationCancelled: "已取消",
	delegationSkipped: "已跳過",
	delegationPaused: "已暫停",
	delegationWaiting: "等待確認",
	delegationQueued: "排隊中",
	delegationUnconfirmed: "尚未確認",
	delegationAccepted: "已接收",
	delegationReceiptPending: "等待接收",
	delegationReceiptAccepted: "已委派",
	delegationRunning: "執行中",
	delegationBack: "返回任務清單",
	delegationOpenSession: "開啟會話",
	delegationProgress: "進度",
	delegationCreated: "任務已委派",
	待办: "待辦",
	sundayHistoryReset: "重設對話",
	sundayHistoryResetDetail: "之前的對話將移至歷史封存，不會刪除。已委派的任務不受影響。",
	sundayHistoryResetConfirm: "封存並重設",
	sundayArchiveDelete: "刪除",
	sundayArchiveRestore: "找回",
	sundayArchiveRestored: "已找回",
	sundayArchiveRestoredDetail: "摘要已作為 Markdown 加入目前上下文，現有對話不變。",
	sundayArchiveDeleteConfirm: "永久刪除此封存？此操作無法復原，現有對話不受影響。",
	sundayArchiveConfirmDelete: "確認刪除",
	sundayArchiveGenerating: "正在產生摘要…",
	sundayArchiveDigest: "摘要",
	sundayArchiveSummary: "查看摘要",
	sundayArchiveOriginal: "查看原文",
	sundayHistoryArchives: "歷史封存",
	sundayHistoryLoading: "正在讀取…",
	sundayHistoryEarlier: "查看更多歷史",
	sundayHistoryEmpty: "暫無歷史記錄",
	sundayHistoryBusy: "Sunday 正在工作，請等待或結束目前對話後重試。",
	sundayHistoryRetry: "重試",
	sundayHistoryUnavailable: "暫時無法讀取封存",
	sundayCenterProfile: "編輯資料",
	sundayCenterActive: "進行中",
	sundayCenterInstructions: "自訂提示詞",
	sundayCenterInstructionsHint: "僅對個人助理生效，不影響專案對話。下一輪使用新指令。",
	sundayCenterInstructionsPlaceholder: "例如：回覆簡潔，重要事項主動提醒我。"
}, Ps = {
	反馈: "フィードバック",
	反馈问题: "問題を報告",
	复制并打开反馈页: "コピーして報告ページを開く",
	仅复制: "コピーのみ",
	"以下是可编辑的报错草稿。GitHub 反馈为公开内容，请检查是否包含隐私信息。不会自动提交。": "編集できるエラー報告の下書きです。GitHub の報告は公開されます。個人情報を確認してください。自動送信されません。",
	反馈草稿: "報告の下書き",
	"已复制反馈草稿。": "下書きをコピーしました。",
	"已复制。请在 GitHub 粘贴并提交反馈。": "コピーしました。GitHub に貼り付けて報告してください。",
	"已复制，但未能打开反馈页。请手动打开链接。": "コピーしましたが報告ページを開けません。リンクを開いてください。",
	"复制失败，请手动选中草稿复制。": "コピーに失敗しました。下書きを手動で選択してコピーしてください。",
	诊断详情: "診断の詳細",
	查看诊断详情: "診断の詳細を表示",
	完整诊断信息: "診断情報の全文",
	"填写后优先使用此代理。留空时自动使用 Easy Net 已连接的代理，再尝试 Windows 手动系统代理；均未设置时直连。直连地址保持直连，网页界面仍遵循系统设置。": "ここで指定したプロキシが優先されます。空欄の場合、接続中の Easy Net、Windows の手動プロキシ設定の順に使用し、どちらも未設定なら直接接続します。除外アドレスは直接接続し、Web ページはシステム設定に従います。",
	网络代理管理: "ネットワークプロキシ管理",
	"Easy Net 导航": "Easy Net ナビゲーション",
	连接由你掌控: "接続を自分で管理",
	代理连接: "プロキシ接続",
	"仅控制 Easy Net 本地代理，不会自动修改 Windows 系统代理。": "Easy Net のローカルプロキシだけを操作します。Windows のシステムプロキシは変更しません。",
	"切换中…": "切り替え中…",
	代理未就绪: "プロキシは準備中です",
	代理连接路径: "プロキシ接続経路",
	暂无地址: "アドレスはまだありません",
	代理下载速度波形: "プロキシのダウンロード速度の推移",
	"正在收集代理流量…": "プロキシ通信量を取得中…",
	"代理未连接，未采样": "未接続のため通信サンプルはありません",
	实时代理流量: "プロキシのリアルタイム通信量",
	公网出口位置: "公開出口の所在地",
	节点名称不是公网出口位置: "ノード名は実際の公開出口所在地を示しません。",
	"下载（实时）": "ダウンロード（リアルタイム）",
	"上传（实时）": "アップロード（リアルタイム）",
	节点选择: "ノードを選択",
	按节点名称中的地区筛选: "ノード名の地域で絞り込む",
	亚洲: "アジア",
	美洲: "南北アメリカ",
	信号: "信号",
	路由模式: "ルーティングモード",
	"按规则分流访问流量（推荐）": "ルールに従って通信を振り分けます（推奨）",
	"送入 Easy Net 的连接统一使用全局线路。": "Easy Net に送信された接続はグローバル経路を使用します。",
	"送入 Easy Net 的连接直接访问，不经订阅节点。": "Easy Net に送信された接続は購読ノードを経由しません。",
	"开启代理后可切换路由模式。": "プロキシに接続するとモードを切り替えられます。",
	订阅管理: "購読を管理",
	我的订阅: "自分の購読",
	"更新于 {time}": "更新: {time}",
	本地导入的配置: "ローカルから読み込んだ設定",
	还没有订阅: "購読はまだありません",
	"正在读取节点…": "ノードを読み込み中…",
	"出口 IP 未检测": "出口 IP は未確認",
	不经过订阅节点: "購読ノードは経由しません",
	此选中线路会阻止连接: "選択した経路は接続をブロックします",
	等待代理返回线路信息: "プロキシの経路情報を待機中",
	开启代理后加载线路: "接続すると経路が読み込まれます",
	"按延迟估算，第 {level} 档": "遅延に基づく目安：レベル {level}",
	"测试 {node} 的延迟": "{node} の遅延を測定",
	当前分组没有可选线路: "このグループに経路がありません",
	没有匹配的线路: "一致する経路がありません",
	选择最快: "最速を選択",
	未测速: "未測定",
	"测速中…": "測定中…",
	未检测: "未確認",
	"正在读取网络状态…": "ネットワーク状態を読み込み中…",
	"未启用模型（{0}）": "無効なモデル（{0}）",
	"更新信息已刷新，请确认后重新下载。": "アップデート情報を更新しました。確認してから、もう一度ダウンロードしてください。",
	语音识别模块: "音声認識モジュール",
	语音播报模块: "読み上げモジュール",
	音色工坊依赖: "ボイス工房の依存関係",
	已保存模型选择: "モデルの選択を保存しました",
	全局约束已保存: "共通の指示を保存しました",
	需要准备: "準備が必要",
	此设备不支持: "このデバイスでは非対応",
	状态不可用: "状態を確認できません",
	"没有可用的实时模型。请先在模型与供应商设置中配置。": "利用できるリアルタイムモデルがありません。「モデルとプロバイダー」で設定してください。",
	"已保存的模型不可用。请选择一个可用模型。": "保存したモデルが利用できません。利用可能なモデルを選択してください。",
	打开语音设置: "音声設定を開く",
	朗读桌面字幕: "デスクトップ字幕を読み上げる",
	"请不要使用控制字符，且不超过 2000 字。": "制御文字は使わず、2,000 文字以内で入力してください。",
	约束有未保存的修改: "指示の変更が未保存です",
	保存约束: "指示を保存",
	"Sunday 更新": "Sunday の更新",
	"Sunday 下载": "Sunday のダウンロード",
	正在读取状态: "状態を取得中",
	待下载: "未ダウンロード",
	正在解包: "展開中",
	下载未完成: "ダウンロード未完了",
	工坊正在训练: "音声ワークショップで学習中",
	此设备暂不支持: "このデバイスは非対応",
	未开始: "未開始",
	正在移交安装: "インストーラーを起動中",
	"连接暂不可用，正在重新读取": "接続できません。再試行中…",
	"已下载并校验，待安装": "検証済み・インストール可能",
	"已知缺件 {size}，另有组件大小待确认": "{size} が必要・ほかのサイズは未確定",
	部分组件大小待确认: "一部のサイズは未確定",
	"还需下载 {size}": "残り {size}",
	"当前文件 {received} / {total}": "現在のファイル {received} / {total}",
	"已接收 {received}，总量待确认": "{received} 受信済み・合計未確定",
	正在停止: "停止中",
	"下载未完成，请重试。": "ダウンロードが完了しませんでした。再試行してください。",
	"网络中断，可重试。": "接続が切れました。再試行できます。",
	"无法写入，请检查空间或权限。": "書き込めません。空き容量と権限を確認してください。",
	"文件未通过校验，请重试。": "ファイルを検証できませんでした。再試行してください。",
	"已有任务正在进行，请稍后重试。": "別の処理が実行中です。しばらくしてから再試行してください。",
	正在校验安装包: "インストールパッケージを検証中",
	"离开这里，下载也会继续。可在「下载」或语音设置查看进度。": "この画面を閉じてもダウンロードは続きます。「ダウンロード」か音声設定で確認できます。",
	下载阶段未完成: "ダウンロードに失敗",
	文件校验未完成: "検証未完了",
	解包未完成: "展開未完了",
	代理: "プロキシ",
	加速: "高速化",
	互联: "デバイス連携",
	网络检查: "ネットワーク診断",
	"网络与 DNS": "ネットワークと DNS",
	连接: "接続",
	防护: "保護",
	高级与记录: "詳細とログ",
	"听得到，也看得到共享画面。": "マイクと画面共有の準備ができました。",
	"麦克风就绪，正在等待共享画面。": "マイクは準備できました。共有画面を待っています。",
	"已收到共享画面，正在准备麦克风。": "共有画面が届きました。マイクを準備しています。",
	"正在准备麦克风和共享画面。": "マイクと画面共有を準備しています。",
	"未收到共享屏幕的第一帧，实时模式已停止。": "共有画面が届かなかったため、リアルタイムモードを停止しました。",
	实时模式模型: "リアルタイムモデル",
	"请在更多中选择可用的实时模型。": "その他のメニューから利用できるリアルタイムモデルを選択してください。",
	"所选模型下次进入生效。": "選択したモデルは次回開始時に適用されます。",
	"实时模式使用所选模型 {0}，会开启整屏共享和麦克风。": "リアルタイムモードでは {0} を使用し、画面全体の共有とマイクをオンにします。",
	"正在共享整屏。结束实时模式可停止共享。": "画面全体を共有中。リアルタイムモードを終了すると共有も停止します。",
	"屏幕画面和识别文字会发送至 OpenCode Go；麦克风音频留在本机。": "画面の画像と文字起こしは OpenCode Go に送信されます。マイク音声はデバイス内に留まります。",
	"无法读取实时模式模型。": "リアルタイムモデルを読み込めませんでした。",
	"无法保存实时模式模型。": "リアルタイムモデルを保存できませんでした。",
	实时模型选项: "リアルタイムモデルの選択",
	"使用本地 Tide": "ローカル Tide を使用",
	"使用 OpenCode Go 会发送所选共享画面和语音转写；麦克风音频留在本机。": "OpenCode Go に選択した共有画面と文字起こしを送信します。マイク音声はデバイス内に残ります。",
	"使用 OpenCode Go": "OpenCode Go を使用",
	"进入后共享整个屏幕并启用麦克风。使用本地 Tide 时，实时输入输出只在本机处理。": "リアルタイムモードでは画面全体とマイクを使用します。ローカル Tide では、リアルタイムの入出力はこのデバイス内で処理されます。",
	语音: "音声",
	正在朗读: "読み上げ中",
	"显存不足，请释放显存后重试": "GPU メモリが不足しています。空きを確保して再試行してください。",
	关闭本地听写: "ローカル音声入力を閉じる",
	朗读回复: "返信を読み上げる",
	"本机合成，正文不上传": "音声合成は端末内で行われ、本文は送信されません",
	下载并朗读: "ダウンロードして読み上げる",
	正在校验语音包: "音声パックを検証中",
	正在下载语音包: "音声パックをダウンロード中",
	语音包进度: "音声パックの進行状況",
	检查语音包: "音声パックを確認中",
	上一句: "前の文",
	下一句: "次の文",
	朗读音色: "声の種類",
	朗读语气: "話し方",
	朗读速度: "読み上げ速度",
	等待下一句: "次の発話を待っています",
	正在合成语音: "音声を合成中",
	继续朗读: "読み上げを再開",
	暂停朗读: "読み上げを一時停止",
	停止朗读: "読み上げを停止",
	此版本暂不支持本机朗读: "このバージョンでは端末内の読み上げは利用できません",
	这条回复没有可朗读的正文: "読み上げられる本文がありません",
	"回复过长，暂时无法朗读": "返信が長すぎるため読み上げられません",
	"语音包下载中断，请检查网络": "ダウンロードが中断されました。ネットワークを確認してください",
	语音包安装空间不足: "音声パックの空き容量が不足しています",
	"语音包校验失败，请重新下载": "音声パックを検証できません。再ダウンロードしてください",
	未能安装语音包: "音声パックをインストールできませんでした",
	"朗读中断，请重试": "読み上げが中断されました。再試行してください",
	月白: "月白",
	春禾: "春禾",
	青屿: "青嶼",
	澄川: "澄川",
	随文变调: "おまかせ",
	自然: "自然",
	轻柔: "優しく",
	明快: "明るく",
	沉稳: "落ち着いて",
	好奇: "好奇心",
	sunday: "sunday",
	"sunday · 情感合成": "sunday · 感情音声",
	"轻量合成 · CPU": "軽量音声 · CPU",
	舒缓: "ゆったり",
	常速: "標準",
	轻快: "軽快",
	"显存不足，请释放显存或改用轻量音色": "GPU メモリが不足しています。空き容量を増やすか軽量音声に切り替えてください。",
	后台模型: "バックグラウンドモデル",
	跟随聊天模型: "チャットモデルに従う",
	"后台模型不可用时，使用当前或最近的聊天模型。": "バックグラウンドモデルが利用できない場合は、現在または直近のチャットモデルを使います。",
	继续配置: "設定を続ける",
	自定义服务: "カスタムサービス",
	选择预设: "プリセットを選ぶ",
	"自动整理记忆，并在会话中使用。": "メモリを自動で整理し、会話で使用します。",
	代理偏好: "エージェント設定",
	偏好: "設定",
	"这些偏好适用于整个工作台，可随时在设置中调整。": "ワークスペース全体に適用されます。設定からいつでも変更できます。",
	默认审批: "既定の承認方法",
	主动记忆: "アクティブメモリ",
	"例如：用中文回复，并在修改文件前说明计划。": "例：日本語で回答し、ファイルを変更する前に計画を説明してください。",
	直接开始: "すぐに始める",
	"稍后配置，直接开始": "あとで設定して、今すぐ開始",
	配置进度: "設定の進行状況",
	连接第一个模型: "最初のモデルを接続",
	"正在检查并保存…": "確認して保存中…",
	验证并继续: "確認して続ける",
	"这里只检查模型列表，不发送聊天请求。服务没有模型列表时，可先保存，实际可用性以聊天为准。": "ここではモデル一覧のみを確認し、チャットは送信しません。一覧がないサービスも保存できます。実際にチャットして動作を確認してください。",
	会话模式: "会話モード",
	轻度: "軽め",
	中等: "中程度",
	高强度: "高め",
	完成配置: "設定を完了",
	"无法打开会话：{0}": "会話を開けませんでした：{0}",
	新人引导: "はじめてのガイド",
	打开工作目录: "作業フォルダーを開く",
	发送第一条消息: "最初のメッセージを送る",
	连接聊天模型: "チャットモデルを接続する",
	选一个工作目录: "作業フォルダーを選ぶ",
	"选择已有项目打开会话，也可以用其他文件夹新建项目。": "既存のプロジェクトを選んで会話を開くか、別のフォルダーでプロジェクトを作成できます。",
	"选一个文件夹作为项目。Sunday 会一起创建并打开第一个会话。": "プロジェクトに使うフォルダーを選んでください。Sunday が最初の会話を作成して開きます。",
	"输入你想做的事，或把下面的示例填入输入框。": "やりたいことを入力するか、下の例文を入力欄に追加してください。",
	去输入: "入力する",
	新人引导已完成: "ガイドが完了しました",
	"你可以在当前会话里继续工作。": "この会話で作業を続けられます。",
	请选择模型服务: "モデルサービスを選択",
	配置聊天模型: "チャットモデルの設定",
	"选择你已有账号的服务，或添加兼容 OpenAI 接口的服务。": "アカウントをお持ちのサービスを選ぶか、OpenAI 互換のサービスを追加してください。",
	模型服务: "モデルサービス",
	服务名称: "サービス名",
	"填写服务商提供的模型 ID": "サービスが指定するモデル ID を入力",
	"获取 API Key": "API キーを取得",
	服务文档: "サービスのドキュメント",
	稍后配置: "後で設定",
	"自定义（兼容 OpenAI）": "カスタム（OpenAI 互換）",
	"选择模型服务并填写 API Key": "モデルサービスを選び、API キーを入力",
	"开始使用 Sunday": "Sunday を始める",
	"无法退出 Sunday。请完全退出应用，让安装程序继续。": "Sunday を終了できませんでした。インストールを続けるには、アプリを完全に終了してください。",
	交互内容: "インタラクティブコンテンツ",
	"关掉卡片不会中断下载，可以继续用 Sunday；点左上角的更新图标回来看进度。": "カードを閉じてもダウンロードは続きます。Sunday を使いながら、左上の更新アイコンから進捗を確認できます。",
	"安装包已下载并校验；点「立即安装」后 Sunday 会退出，装好后自动打开。": "インストーラーはダウンロードと検証が完了しています。「今すぐインストール」を押すと Sunday が終了し、完了後に自動で起動します。",
	更新已就绪: "アップデートの準備ができました",
	查看代码: "コードを表示",
	"交互内容运行失败，可查看代码或重试": "実行に失敗しました。コードを確認するか、再試行してください。",
	"交互内容过大，请缩小后重试": "コンテンツが大きすぎます。縮小して再試行してください。",
	"交互内容未能加载，可查看代码或重试": "読み込めませんでした。コードを確認するか、再試行してください。",
	成稿: "下書き",
	编辑成稿: "下書きを編集",
	说明: "補足",
	信息: "情報",
	提示: "ヒント",
	注意: "注意",
	警告: "警告",
	" · 依赖保留": "· 依存関係は保持されます",
	" · 待审核 {0}": "· レビュー保留中 {0}",
	" 个": " 件",
	" 个记录": "レコード",
	" 分组": "グループ化",
	" 子代理时间线": "サブエージェントのタイムライン",
	" 时间线": "タイムライン",
	" 条": " 件",
	" 的记录": "の記録",
	" 输入框": "入力ボックス",
	"# Sub-agent 委派指南\n在此编写自然语言指令，将注入到主 Agent 系统提示词中…": "# サブエージェント委任ガイド メインのエージェント システム プロンプト ワードに挿入される自然言語命令をここに記述します...",
	"# 全局约束\n对所有项目生效的指令。项目级 AGENTS.md 会在此基础上叠加…": "# グローバル制約は、すべてのプロジェクトに有効なディレクティブです。プロジェクト レベルの AGENTS.md がこの上にオーバーレイされます。",
	"# 输入：{0}": "# 入力: {0}",
	"# 输出：{0}": "# 出力: {0}",
	"# 项目级约束\n项目专属指令，会叠加在全局约束之上…": "# プロジェクト レベルの制約 プロジェクト固有の指示はグローバル制約に重ねられます...",
	"(项目根)": "(プロジェクトルート)",
	"* 或工具名，多个用 | 分隔": "* またはツール名。複数は | で区切られます。",
	"+ 添加节点": "+ ノードを追加",
	"+ 添加输入": "+ 入力を追加",
	"+ 添加输出": "+ 出力を追加",
	"+ 输入端口": "+入力ポート",
	"+ 输出端口": "+ 出力ポート",
	"AGENTS.md · 移动端全局规则": "AGENTS.md · モバイル グローバル ルール",
	"AGENTS.md 内容": "AGENTS.md コンテンツ",
	"AGENTS.md 已保存": "AGENTS.md が保存されました",
	"AI 创意": "AI の創造性",
	"AI 模式": "AIモード",
	"AI（兼容）": "AI(互換)",
	"API 地址": "APIアドレス",
	"API 基础 URL": "API ベース URL",
	"API 基础 URL 必须与所选供应商一致": "API ベース URL は選択したプロバイダーと一致する必要があります",
	"API 配置": "API 構成",
	"Agent 保护区域": "エージェント保護領域",
	"Agent 工具": "エージェントツール",
	"Agent 生成": "エージェントの生成",
	"Agent 锁定了这段内容": "エージェントはこのコンテンツをロックしました",
	"Core App Server 连接失败": "コア アプリ サーバーの接続に失敗しました",
	"DuckDuckGo 本地代理端口": "DuckDuckGo ローカル プロキシ ポート",
	"DuckDuckGo 本地代理端口（可选）": "DuckDuckGo ローカル プロキシ ポート (オプション)",
	"Enter 续列表 · Tab 缩进": "Enter キーを押してリストを続行します · Tab キーを押してインデントします",
	"GPL/AGPL 组件以独立进程运行、仓库不携带代码；LamTools 仅按固定 JSON 契约调用（详见 docs/web-search-module.md）。": "GPL/AGPL コンポーネントは独立したプロセスとして実行され、リポジトリにはコードが含まれません。 LamTools は、固定された JSON コントラクトに従ってのみ呼び出されます (詳細については、docs/web-search-module.md を参照してください)。",
	"HTTP 代理": "HTTP プロキシ",
	"ISO 时间": "ISO 時間",
	"JSON 文件与模板": "JSON ファイルとテンプレート",
	"Linux 直接运行本机命令，不提供 Windows shell 选择。": "Linux はネイティブ コマンドを直接実行し、Windows シェル オプションを提供しません。",
	"MCP 工具名": "MCP ツール名",
	"MCP 工具名不能为空": "MCP ツール名を空にすることはできません",
	"Markdown 笔记工作区": "マークダウン ノート ワークスペース",
	"Python 脚本": "Python スクリプト",
	"Python 脚本（兼容）": "Python スクリプト (互換性あり)",
	"Python 表达式": "Python 式",
	"RAG 不可用": "RAG は使用できません",
	"SKILL.md 正文，加载后应遵循的指引": "SKILL.md テキスト、ロード後に従うべきガイドライン",
	"Study 未启用": "スタディが有効になっていません",
	"Sub Agent 思考模式": "サブエージェントの思考モード",
	"Sub Agent 模型": "サブエージェントモデル",
	"Sunday 工作区": "日曜日のワークスペース",
	"Sunday 设置": "日曜日の設定",
	"URL 不能为空": "URL を空にすることはできません",
	"Web Search 引擎": "ウェブ検索エンジン",
	"[…截断，仅显示尾部…]\n": "[...切り詰められ、尾部のみが表示されています...]",
	"^子代理\\s+(.+?)\\s+({0})\\s*[：:]\\s*([\\s\\S]+)$": "^サブエージェント\\s+(.+?)\\s+({0})\\s*[::]\\s*([\\s\\S]+)$",
	"^子代理\\s+(.+?)\\s+({0})\\s*。?\\s*$": "^サブエージェント\\s+(.+?)\\s+({0})\\s*。 ?\\s*$",
	"at（ISO 时间）": "(ISO 時間)",
	"baidu（百度，国内可达）": "baidu (Baidu、中国でアクセス可能)",
	"bing（必应中文）": "bing (Bing 中国語)",
	"command (Shell 命令)": "コマンド (シェルコマンド)",
	"command 不能为空": "コマンドを空にすることはできません",
	"ddg（DuckDuckGo，海外）": "ddg (DuckDuckGo、海外)",
	"hook 失败时阻断执行": "フックが失敗した場合に実行をブロックする",
	"hooks.json 内容": "hooks.jsonコンテンツ",
	"hooks.json 当前无法解析（不是合法 JSON），已取消保存。请先到「原始配置」视图修复后再添加 Hook。": "hooks.json は現在解析できず (正当な JSON ではない)、キャンセルされました。 「元の構成」ビューに移動して修復し、フックを追加してください。",
	"http (HTTP 请求)": "http (HTTP リクエスト)",
	"load_context.jsonc · 移动端全局加载规则": "load_context.jsonc · モバイル端末のグローバル読み込みルール",
	"mcp (MCP 工具)": "mcp (MCP ツール)",
	"prompt (内联提示)": "プロンプト (インラインプロンプト)",
	"websearch.jsonc 内容": "websearch.jsonc コンテンツ",
	"y = x * 2（输入端口名当变量，给输出端口名赋值）": "y = x * 2 (入力ポート名を変数として使用し、値を出力ポート名に割り当てます)",
	"{0} {1}": "{0} {1}",
	"{0} {1} {2}": "{0} {1} {2}",
	"{0} {1} 失败{2}": "{0} {1} が失敗しました {2}",
	"{0} {1} 详情": "{0} {1} の詳細",
	"{0} {1}{2}": "{0} {1}{2}",
	"{0} · 文件保留": "{0} · ファイルの保持",
	"{0} · 项目设置": "{0} · プロジェクト設定",
	"{0} › {1}编辑 {2}": "{0} › {1}編集 {2}",
	"{0} › 编辑 {1}": "{0} › {1} を編集",
	"{0} 个工具": "{0} ツール",
	"{0} 个文件": "{0} ファイル",
	"{0} 个文件 · {1}": "{0} ファイル · {1}",
	"{0} 个进程 · {1} 个运行中": "{0} プロセス · {1} が実行中",
	"{0} 会话操作": "{0} セッション操作",
	"{0} 分段": "{0} セグメント",
	"{0} 分钟前": "{0}分前",
	"{0} 天前": "{0}日前",
	"{0} 学习进度 {1}%": "{0} 学習の進行状況 {1}%",
	"{0} 小时前": "{0}時間前",
	"{0} 开关": "{0} の切り替え",
	"{0} 成果操作": "{0} 結果操作",
	"{0} 文本预览": "{0} テキスト プレビュー",
	"{0} 文档": "{0} ドキュメント",
	"{0} 次调用": "{0} 回の呼び出し",
	"{0} 段": "{0} セグメント",
	"{0} 的操作": "{0} の操作",
	"{0} 的格式工具": "{0} の書式設定ツール",
	"{0} 的过程": "{0}のプロセス",
	"{0} 秒": "{0} 秒",
	"{0} 至 {1}": "{0} から {1}",
	"{0} 行": "{0} 行",
	"{0} 详情": "{0} の詳細",
	"{0} 附件操作": "{0} アタッチメント操作",
	"{0} 项 · 文件保留": "{0} 個のアイテム · ファイルが保持されました",
	"{0} 项目操作": "{0} プロジェクトの操作",
	"{0}/.lam/config/subagent/settings.json": "{0}/.lam/config/subagent/settings.json",
	"{0}/{1} 在线": "{0}/{1} オンライン",
	"{0}s 后重试：{1}": "{0} 秒後に再試行: {1}",
	"{0}{1}": "{0}{1}",
	"{0}关闭 {1}": "{0} オフ {1}",
	"{0}内容": "{0} コンテンツ",
	"{0}分": "{0} ポイント",
	"{0}原上下文已保留": "{0}元のコンテキストが保持されています",
	"{0}向 {1} 发送消息": "{0} が {1} にメッセージを送信しました",
	"{0}天": "{0} 日",
	"{0}小时": "{0}時間",
	"{0}必须是正数": "{0} は正の数である必要があります",
	"{0}接收 {1} 的消息": "{0} が {1} からメッセージを受信しました",
	"{0}操作": "{0} オペレーション",
	"{0}月{1}日": "{0}月{1}日",
	"{0}标题": "{0} タイトル",
	"{0}说明": "{0} 説明",
	"{0}运行详情": "{0} 操作の詳細",
	"{0}颜色节点": "{0} カラーノード",
	"{0}（{1}–{2}）": "{0} ({1}–{2})",
	"{0}（当前配置）": "{0} (現在の構成)",
	"{0}，不可点击": "{0}、クリックできません",
	"{0}，打开子代理面板": "{0}、サブエージェント パネルを開きます",
	"· 优先级": "· 優先度",
	"· 历史": "· 履歴",
	"· 对话": "· ダイアログ",
	"· 将自动添加模板内模型": "· テンプレート内モデルは自動的に追加されます",
	"· 已登录": "· ログインしました",
	"· 来源：": "· ソース:",
	"· 运行": "· 実行",
	通过: "合格",
	"。注入顺序：先全局约束（.lam/core/config/AGENTS.md），再本文件，两者相加。全局约束在「设置 → 上下文」内编辑。": "。注入順序: 最初にグローバル制約 (.lam/core/config/AGENTS.md)、次にこのファイルを追加し、その 2 つを追加します。グローバル制約は「設定 → コンテキスト」で編集します。",
	"「{0}」文件夹里的方案 — 点开读全文，就绪后开工。": "「{0}」フォルダー内の計画 - クリックして全文を読み、準備ができたら作業を開始します。",
	"」将被删除": "\"削除されます\"",
	"」将被删除，且无法恢复。": "\" は削除されるため、復元できません。",
	"」文件夹里的方案 — 点开读全文，就绪后开工。": "「フォルダー内の計画 - クリックして全文を読み、準備ができたら作業を開始します。",
	"」文件夹；写好后就出现在这里。 方案是一篇普通的 Markdown 文档，你也可以直接新建一篇来写。": "\"フォルダー。書き込み後、ここに表示されます。プランは通常の Markdown ドキュメントですが、新しく作成して書き込むこともできます。",
	"」还有没保存的内容，离开就会丢掉。": "「未保存のコンテンツがあり、終了すると失われます。」",
	"一个 Step 是一次模型响应及其后续工具结果；默认保留 0 个 Step，历史会全部汇总；随后程序会将最新 20 条用户指令原文追加为编号的“Recent user messages”段落。令牌预算不足时较早条目会静默丢弃。": "ステップはモデルの応答とその後のツールの結果です。 0 ステップはデフォルトで保持され、履歴が要約されます。その後、プログラムは、最新 20 件のユーザー指示の元のテキストを番号付きの「最近のユーザー メッセージ」段落として追加します。トークンのバジェットが不十分な場合、古いエントリは警告なしに破棄されます。",
	"一个本地优先的 Agent 工作台：管理会话、记忆与自动化任务， 你的数据与配置都留在本机。": "ローカルファーストのエージェント ワークベンチ: データと構成をローカルに保ちながら、セッション、メモリ、自動タスクを管理します。",
	一句话说明这个技能的用途: "このスキルの目的を一文で説明してください",
	一次性: "使い捨て",
	"一次性触发器需要 at 时间": "ワンタイムトリガーには一度に必要があります",
	上一步: "前のステップ",
	上一页附件: "前のページの添付ファイル",
	上下文: "コンテキスト",
	"上下文 {0}（{1}）": "コンテキスト {0} ({1})",
	"上下文、输出、Temperature 与高级适配": "コンテキスト、出力、温度、および高度な適応",
	上下文占用: "コンテキストが占有されています",
	上下文压缩: "コンテキスト圧縮",
	上下文已压缩: "コンテキストが圧縮されました",
	上下文窗口: "コンテキストウィンドウ",
	上下文菜单: "コンテキストメニュー",
	"上传中…": "アップロード中...",
	上传失败: "アップロードに失敗しました",
	"上传失败 {0} 个 — {1}": "アップロードに失敗しました {0} — {1}",
	上传文件: "ファイルをアップロードします",
	"上传文件，或让助手把要留存的产出归入资料库。": "ファイルをアップロードするか、アシスタントに出力をライブラリに保存させます。",
	上移: "上に移動",
	"上移 {0}": "{0} 上に移動",
	上级目录: "親ディレクトリ",
	上页: "前のページ",
	下一个模式: "次のモード",
	下一页附件: "次のページの添付ファイル",
	下次: "次回",
	下移: "下に移動",
	"下移 {0}": "{0} の下に移動します",
	"下载 {0}%": "ダウンロード {0}%",
	下载中: "ダウンロード中",
	"下载中…": "ダウンロード中...",
	下载安装包: "インストールパッケージをダウンロードする",
	"下载完成 100%": "ダウンロードが 100% 完了しました",
	"下载完成后点击「立即安装」。": "ダウンロード後、「今すぐインストール」をクリックします。",
	"下载完成后请先退出 Sunday，再运行安装包完成升级。": "ダウンロード後、アップグレードを完了するためにインストール パッケージを実行する前に日曜日を終了してください。",
	下页: "次のページ",
	不使用代理的地址: "プロキシなしのアドレス",
	不可用: "利用できません",
	不归档: "アーカイブされていません",
	不迭代: "反復していません",
	全部星级: "すべての評価",
	按最低星级筛选: "最低評価で絞り込む",
	不限: "制限なし",
	"与运行时的确认通道已断开，恢复连接后才能提交选择。": "ランタイムへの確認チャネルが切断されており、接続が復元されるまで選択を送信できません。",
	个: "個人的な",
	"个 · 工作流 revision": "個別・ワークフロー改訂",
	个产物: "製品",
	个人: "個人用",
	个文件: "ファイル",
	个条目: "アイテム",
	个模型: "モデル",
	"个模型，可来自多个供应商": "モデルは複数のベンダーからのものである可能性があります",
	个节点: "ノード",
	中: "中",
	"中止（默认）": "中止 (デフォルト)",
	中继: "リレー",
	"中继.{0}": "リレー。{0}",
	中继点: "中継ポイント",
	中间产物: "中間生成物",
	"中（默认）": "中 (デフォルト)",
	"为 {0} 添加第一个模型": "{0} の最初のモデルを追加しています",
	"为不同工作模式配置模型可用的工具。": "さまざまな作業モードのモデルを構成するために使用できるツール。",
	"为供应商添加一个可调用的模型。": "サプライヤー用の呼び出し可能モデルを追加します。",
	主导航: "メインナビゲーション",
	主界面: "メインインターフェイス",
	主题: "テーマ",
	"主题会即时同步到当前 Sunday 界面。": "テーマは現在の日曜日のインターフェースに即座に同期されます。",
	"主题和密度只影响当前 Sunday 界面。": "テーマと密度は、現在の日曜日のインターフェイスにのみ影響します。",
	主题预设: "テーマのプリセット",
	"之后可在 Sunday 设置中继续添加供应商、模型或调整权限模式。": "後からサプライヤー、モデルを追加したり、日曜日の設定で権限モードを調整したりすることができます。",
	事件: "イベント",
	"事件 · {0}": "イベント · {0}",
	"事件审计（": "イベント監査 (",
	事件类型: "イベントの種類",
	"事件类型，如 artifact.changed": "イベント タイプ (artifact.changed など)",
	"事件触发器需要 event_type": "イベントトリガーにはevent_typeが必要です",
	于: "で",
	产品发布: "製品リリース",
	产物: "製品",
	人工任务: "ヒューマンタスク",
	人工任务已提交: "ヒューマンタスクが送信されました",
	人工协作: "人間のコラボレーション",
	人工审批: "承認",
	"仅在需要时暴露给 Agent": "必要な場合にのみエージェントに公開される",
	"仅展示用户、中间产物与产物三类。移除只改变成果库状态，不删除文件。": "ユーザー、中間製品、製品の 3 つのカテゴリのみが表示されます。削除すると、結果ライブラリのステータスが変更されるだけで、ファイルは削除されません。",
	"仅支持 .zip 安装包：{0}": ".zip インストール パッケージのみがサポートされています: {0}",
	仅用于建立设备信任: "デバイスの信頼を確立するためにのみ使用されます",
	从一个新会话开始: "新しいセッションから開始する",
	"从左侧文件树打开一篇笔记。": "左側のファイル ツリーからメモを開きます。",
	"从左侧添加一个模型供应商，开始使用 Sunday。": "日曜日の使用を開始するには、左側からモデル プロバイダーを追加します。",
	从当前环境导入: "現在の環境からインポート",
	从成果库移除: "結果ライブラリから削除",
	"从成果库移除 (": "リポジトリから削除されました (",
	"从成果库移除 {0}": "成果ライブラリから {0} を削除",
	"从成果库移除？": "結果ライブラリから削除しますか?",
	从收藏移除: "お気に入りから削除",
	从此处另开会话: "ここから新しいセッションを開きます",
	从此节点运行: "このノードから実行します",
	"从此节点运行…": "このノードから実行中...",
	"从第 {0} 行": "行 {0} から",
	从设备文件中选择: "デバイスファイルから選択",
	从资料库移除: "ライブラリから削除",
	代码: "コード",
	代码开发: "コード開発",
	任务: "タスク",
	"任务 {0}…": "タスク {0}...",
	"任务创建后，这里会显示每次运行的时间与结果。": "タスクが作成されると、各実行の時間と結果がここに表示されます。",
	任务已处理: "タスクが処理されました",
	任务数量: "タスクの数",
	任务标题: "タスクのタイトル",
	任务类型: "タスクの種類",
	"任务类型 {0}": "タスクタイプ {0}",
	"任务类型“{0}”重复，请保留一条。": "タスク タイプ \"{0}\" が重複しています。1 つを保持してください。",
	"任务运行中，请先停止任务再分叉": "タスクは実行中です。フォークする前にタスクを停止してください。",
	"任务运行中，请先停止任务再回退": "タスクは実行中です。まずタスクを停止してからロールバックしてください。",
	"任务运行中，请先停止任务再编辑": "タスクは実行中です。編集する前にタスクを停止してください。",
	任务页签: "タスクタブ",
	份方案: "計画",
	优先级: "優先度",
	"优先级 {0}": "優先度 {0}",
	会参与激活: "アクティベーションに参加します",
	会话: "セッション",
	会话与项目: "セッションとプロジェクト",
	会话已重命名: "セッションの名前が変更されました",
	会话操作: "セッション操作",
	会话标题: "セッションタイトル",
	估算: "推定",
	位置: "場所",
	低: "低",
	余烬渐变: "エンバーグラデーション",
	作为引导发送: "ブートとして送信されました",
	"使用官方模板自动填充连接信息和模型。": "公式テンプレートを使用して、接続情報とモデルを自動的に入力します。",
	"使用选定模型生成结果。": "選択したモデルを使用して結果を生成します。",
	"使用默认应用打开？": "デフォルトのアプリで開きますか?",
	"例如 C:\\certs\\root-ca.pem": "例: C:\\certs\\root-ca.pem",
	"例如 deepseek-v4-flash": "例:ディープシーク-v4-フラッシュ",
	"例如 http://127.0.0.1:7890": "例: http://127.0.0.1:7890",
	"例如 localhost,127.0.0.1,::1,.example.com,*.corp.com": "たとえば、localhost,127.0.0.1,::1,.example.com,*.corp.com",
	"例如：Free": "例: 無料",
	"例如：Review 最近 24 小时的提交，总结可能引入的 bug 和修复建议": "例: 過去 24 時間の送信内容を確認し、考えられるバグと修復の提案を要約します。",
	"例如：invoice.created": "例: invoice.created",
	"例如：quality >= 0.8": "例: 品質 >= 0.8",
	"例如：代码审查": "例: コードレビュー",
	"例如：偏好": "例: 設定",
	"例如：导出显示进度": "例: エクスポートで進行状況が表示される",
	"例如：我的供应商": "例: 私のサプライヤー",
	"例如：手机项目": "例: 携帯電話プロジェクト",
	"例如：每日同步": "例: 毎日の同期",
	"例如：用户偏好.md": "例: UserPreferences.md",
	"例如：迭代计划": "例: 反復計画",
	供应商: "プロバイダー",
	供应商列表: "サプライヤーリスト",
	供应商名称: "サプライヤー名",
	供应商已删除: "サプライヤーが削除されました",
	供应商已更新: "サプライヤーが更新されました",
	供应商已添加: "サプライヤーが追加されました",
	供应商空状态: "サプライヤー空ステータス",
	供应商详情: "サプライヤーの詳細",
	供应商配置: "サプライヤー構成",
	依赖: "依存関係",
	依赖就绪: "依存関係の準備ができました",
	依赖未知: "不明な依存関係",
	依赖缺失: "依存関係がありません",
	侧栏滚动条: "サイドバーのスクロールバー",
	拖动调整左侧栏宽度: "ドラッグして左側の列の幅を調整します",
	便签: "メモ",
	"便签.{0}": "注意。{0}",
	保存: "保存",
	保存中: "保存中",
	"保存中…": "保存中...",
	"保存为所有项目的全局基线；项目可单独覆盖。": "すべてのプロジェクトのグローバル ベースラインとして保存されました。プロジェクトは個別にオーバーライドできます。",
	保存供应商: "サプライヤーを保存",
	"保存冲突，请选择处理方式": "競合を保存しています。処理方法を選択してください",
	"保存冲突：远端版本已更新。请选择采用远端，或保留本地后重试。": "保存の競合: リモート バージョンが更新されました。リモートのものを使用するか、ローカルに保持して再試行するかを選択してください。",
	保存到: "保存先",
	"保存到全局配置 ~/.lam/core/config/subagent/guide.md。项目级配置请在项目设置内编辑。留空保存则恢复为内置默认。CLI：core subagent guide show/set/edit --scope global": "グローバル構成 ~/.lam/core/config/subagent/guide.md に保存します。プロジェクトレベルの構成は、プロジェクト設定内で編集する必要があります。空白のままにして保存すると、組み込みのデフォルトに復元されます。 CLI: コア サブエージェント ガイド show/set/edit --scope global",
	"保存到项目配置 {0}/.lam/config/subagent/guide.md。留空保存则移除项目级配置，回退到继承的全局 / 内置默认。CLI：core subagent guide show/set/edit --scope project --work-root <root>": "プロジェクト構成 {0}/.lam/config/subagent/guide.md に保存しています。空白として保存すると、プロジェクト レベルの構成が削除され、継承されたグローバル/組み込みのデフォルトに戻ります。 CLI: コア サブエージェント ガイド show/set/edit --scope project --work-root <root>",
	"保存到项目配置 {0}/.lam/config/subagent/settings.json。": "プロジェクト構成 {0}/.lam/config/subagent/settings.json に保存します。",
	"保存后将移除当前项目覆盖，恢复继承全局策略。": "保存後、現在のプロジェクトの上書きが削除され、グローバル ポリシーの継承が復元されます。",
	"保存后新发起的模型、MCP 与命令调用立即按新设置走；已连接的 MCP 服务与已运行的后台命令需重启应用。": "保存後に新しく開始されたモデル、MCP、およびコマンド呼び出しは、新しい設定にすぐに従います。接続されている MCP サービスと実行中のバックグラウンド コマンドを再起動する必要があります。",
	"保存在此设备的应用私有 SQLite 配置中。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。": "このデバイスのアプリのプライベート SQLite 構成に保存されました。 「プロジェクト設定 → プロジェクト」でプロジェクト レベルのルールを編集してください。この 2 つはシステム プロンプト ワードを挿入するために一緒に追加されます。",
	"保存在此设备的应用私有 SQLite 配置中，全局规则叠加到本机工作区。": "このデバイスのアプリプライベート SQLite 構成に保存されたグローバル ルールは、ローカル ワークスペースにオーバーレイされます。",
	"保存失败，修改仍保留在当前编辑器。": "保存に失敗しました。変更は現在のエディタに残っています。",
	"保存失败：{0}": "保存に失敗しました: {0}",
	"保存失败：{0}。你的草稿仍保留，请核对重合区域。": "保存に失敗しました: {0}。下書きはまだ残っています。重なっている部分を確認してください。",
	"保存失败：笔记已被更新，你的草稿仍保留。": "保存に失敗しました: メモは更新されましたが、下書きは残ります。",
	保存工作流: "ワークフローの保存",
	"保存工作流（有未保存修改）": "ワークフローの保存 (未保存の変更あり)",
	保存并切换: "保存して切り替える",
	保存并继续: "保存して続行",
	保存成员: "メンバーの保存",
	保存模型: "モデルの保存",
	保存触发器: "トリガーの保存",
	保存配置: "構成の保存",
	保持电脑运行: "コンピューターを実行し続けます",
	工作时防止自动熄屏: "作業中の画面の自動消灯を防ぐ",
	"任务执行或实时会话期间保持屏幕开启。工作结束后恢复系统设置，手动锁屏和熄屏不受影响。": "タスクの実行中やリアルタイムセッション中は画面を点灯したままにします。作業終了後はシステム設定に戻り、手動で画面のロックや消灯ができます。",
	"保留最近的 Step": "最新のステップを保持します",
	保留本地修改并用远端版本号重试保存: "ローカルの変更を保持し、リモートのバージョン番号を使用して再度保存してください",
	保留本地并重试: "ローカルを維持して再試行してください",
	信任: "信頼",
	修改于: "から変更されました",
	"修改后需重启后端生效。": "変更を有効にするには、バックエンドを再起動する必要があります。",
	"修改范围：原 {0} 行起，新 {1} 行起": "変更範囲: 元の {0} 行から始まり、新しい {1} 行から始まります",
	候选结论: "結論候補",
	值: "値",
	"停止失败：{0}": "停止に失敗しました: {0}",
	停止工作流: "ワークフローを停止します",
	停止运行: "実行を停止しました",
	"停止运行（子代理仍在运行）": "停止しました (サブエージェントはまだ実行中です)",
	停用: "無効にする",
	"停用失败：{0}": "非アクティブ化に失敗しました: {0}",
	允许工作目录外: "作業ディレクトリ外を許可します",
	允许手机控制这台电脑: "電話によるこのコンピュータの制御を許可します",
	允许访问工作目录以外: "作業ディレクトリ外のアクセスを許可する",
	"允许读写工作目录之外的路径。": "作業ディレクトリ外のパスの読み取りと書き込みを許可します。",
	先保存工作流再排队: "キューに入れる前にワークフローを保存します",
	先保存工作流再运行: "ワークフローを実行する前に保存してください",
	先在左侧选择一个项目: "最初に左側の項目を選択してください",
	"先在左侧选择一个项目 — 资料库跟随项目。": "最初に左側でプロジェクトを選択します。ライブラリはプロジェクトに従います。",
	"先在左侧选择一个项目 — 资料库跟随项目文件夹。": "左側でプロジェクトを選択することから始めます。ライブラリはプロジェクト フォルダーに従います。",
	"先提供背景方向，其他区域可继续单独调整。": "最初に背景の方向を指定し、他の領域を個別に調整し続けることができます。",
	"先用 read_file 读回这份方案（它在当前项目之外，读到它需要你先申请访问批准），对照仓库现状核对需求与步骤，有出入的地方先记下结论；": "まず、read_file を使用して計画を読み返し (計画は現在のプロジェクトの外にあり、読むには最初にアクセス承認を申請する必要があります)、倉庫の現在の状況に照らして要件と手順を確認し、矛盾がある場合は結論を書き留めます。",
	"先用 read_file 读回这份方案，对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；": "まず、read_file を使用して計画を読み返し、倉庫の現在の状況に照らして要件と手順を確認し、矛盾がある場合は結論を書き留めて計画ファイルを更新します。",
	先进入一个项目: "最初にプロジェクトを入力してください",
	"先进入一个项目，再操作它的记忆": "最初にプロジェクトを入力してから、そのメモリを操作します",
	先选一个工作目录: "最初に作業ディレクトリを選択してください",
	"克制的中性灰阶。": "抑制されたニュートラル グレースケール。",
	"全局上下文。注入顺序：全局 AGENTS.md（优先级 5）→ 项目 AGENTS.md（10）；load_context 的 addition/except 全局叠加到每个工作区。": "グローバル コンテキスト。注入順序: グローバル AGENTS.md (優先順位 5) → プロジェクト AGENTS.md (10)。 load_context の追加/除外は各ワークスペースにグローバルに重畳されます。",
	全局上下文加载: "グローバル コンテキストの読み込み",
	"全局基线适用于所有项目；项目可按同名任务类型覆盖。": "グローバル ベースラインはすべてのプロジェクトに適用されます。プロジェクトは、同じ名前のタスク タイプによって上書きできます。",
	"全局搜索：跨项目查找会话、消息与学习资料。": "グローバル検索: プロジェクト全体で会話、メッセージ、学習教材を検索します。",
	全局约束: "共通の指示",
	"全局规则作为基线；这里只编辑项目覆盖，同名任务类型以项目规则为准。当前合并后 {0} 条。": "グローバル ルールがベースラインとして使用されます。ここではプロジェクト カバレッジのみが編集され、同じ名前のタスク タイプはプロジェクト ルールの対象となります。現在、{0} 個のアイテムが結合されています。",
	全局记忆: "グローバルメモリ",
	"全应用的出口流量走哪里，以及它们信任哪个根证书。": "すべてのアプリケーションの出力トラフィックはどこに送信され、どのルート証明書が信頼されるのか。",
	全选: "すべて選択",
	全部: "すべて",
	全部删除: "すべて削除",
	全部工具: "すべてのツール",
	全部工具可用: "すべてのツールが利用可能",
	全部状态: "すべてのステータス",
	全部类型: "すべてのタイプ",
	全部角色: "すべての文字",
	公式: "数式",
	"六位数字码 5 分钟内有效且只能使用一次": "6 桁のコードは 5 分以内に有効で、1 回のみ使用できます",
	"共 {0} 个 · 已信任 {1}{2}": "合計 {0} 件 · 信頼済み {1}{2}",
	"共 {0} 个 · 已启用 {1}": "合計 {0} · {1} が有効になりました",
	关于与更新: "このアプリと更新",
	关系: "関係",
	关系图: "関係図",
	关系图例: "関係の凡例",
	关系图加载中: "関係図の読み込み",
	关联: "関連付け",
	关闭: "閉じる",
	关闭并保留草稿: "下書きを残して閉じる",
	"恢复默认？": "デフォルトに戻しますか？",
	"将清除已发布的主题与当前草稿，无法撤销。": "公開済みテーマと現在の下書きが消去されます。元に戻せません。",
	"主题文件过大，请检查是否误选了其他文件": "テーマファイルが大きすぎます。ファイルを確認してください",
	"关闭 Sub Agent": "サブエージェントを閉じる",
	"关闭 {0} 失败": "{0}を閉じることができませんでした",
	"关闭了 {0}": "{0}は閉じられています",
	"关闭后工具从工具集移除；启用但 API 地址为空时，调用返回“未配置生图 API”。": "ツールは、閉じた後にツールセットから削除されます。有効になっているが API アドレスが空の場合、呼び出しは「未構成のグラフ API」を返します。",
	关闭工作流标签: "ワークフローラベルを閉じる",
	"关闭提示：{0}": "プロンプトを閉じる: {0}",
	关闭文本预览: "テキスト プレビューをオフにする",
	关闭网格吸附: "グリッド スナップをオフにする",
	关闭节点目录: "ノードディレクトリを閉じます",
	"关闭设置？": "設定を閉じますか?",
	关闭详情: "詳細を閉じる",
	关闭详细调整: "詳細調整をオフにする",
	关闭配对码: "ペアリング コードをオフにする",
	关闭面板: "パネルを閉じる",
	关闭预览: "プレビューを閉じる",
	其他: "その他",
	其他处理方式: "他の処理方法",
	"其余时间用另一个模式；跨天时段同样有效。": "残りの時間は別のモードを使用してください。日をまたぐ期間も有効です。",
	兼容: "互換性あり",
	"兼容旧版 AI 节点。": "古いバージョンの AI ノードと互換性があります。",
	"兼容旧版 Python 脚本节点。": "Python スクリプト ノードの古いバージョンと互換性があります。",
	"兼容旧版分支节点。": "古いバージョンのブランチ ノードと互換性があります。",
	"兼容旧版转换节点。": "従来の変換ノードと互換性があります。",
	内存中断自动续跑: "メモリ中断後に実行を自動的に再開する",
	内容宽度: "コンテンツの幅",
	"内容（content）": "コンテンツ",
	内核配置: "カーネル構成",
	内置: "内蔵",
	内置默认: "組み込みのデフォルト",
	"内置：": "組み込み:",
	写: "書き込み",
	"写下想法…": "アイデアを書き留めてください...",
	"写下注释…": "メモを書きます...",
	"写点什么，助手下次就会读到它。": "何かを書くと、アシスタントが次回それを読み上げます。",
	"决定工具执行前是否需要你确认。": "ツールが実行前に確認を必要とするかどうかを判断します。",
	"决定模型是否接收图片，以及是否启用推理参数。": "モデルが画像を受信するかどうか、および推論パラメーターが有効かどうかを決定します。",
	"准备开干！": "開始する準備ができました。",
	几号: "番号は何ですか?",
	出错: "エラー",
	分层: "レイヤ化",
	"分支 {0}": "ブランチ {0}",
	"分支（兼容）": "ブランチ (互換)",
	分段: "セグメンテーション",
	分组: "グループ化",
	"分组.{0}": "グループ化。{0}",
	分组键: "グループ化キー",
	打开项目侧栏: "プロジェクトサイドバーを開く",
	收起项目侧栏: "プロジェクトサイドバーを折りたたむ",
	"当前窗口太小，无法分屏": "ウィンドウが小さすぎて分割できません",
	切换侧栏: "サイドバーの切り替え",
	"切换到 ": "に切り替える",
	"切换前要如何处理当前草稿？": "切り替える前に現在のドラフトを処理するにはどうすればよいですか?",
	切换右侧栏: "右の列を切り替えます",
	切换模式: "モードの切り替え",
	"切换模式，当前 {0}": "モードを切り替え（現在：{0}）",
	"列出 {0}": "リスト {0}",
	列出目录: "ディレクトリのリスト",
	列表视图: "リストビュー",
	刚刚: "たった今",
	刚刚打开: "開いたばかりです",
	创建: "作成",
	"创建 {0}": "{0} を作成します",
	"创建一个模型组来整理所有供应商下的模型。": "モデル グループを作成して、すべてのサプライヤーの下でモデルを編成します。",
	创建中: "作成中",
	"创建中…": "作成中...",
	创建了: "作成されました",
	创建你的第一个文件夹: "最初のフォルダーを作成します",
	创建分组来整理常用模型: "グループを作成して一般的に使用されるモデルを整理する",
	"创建失败：{0}": "作成に失敗しました: {0}",
	创建定时任务: "スケジュールされたタスクを作成する",
	创建技能: "スキルの作成",
	创建文件: "ファイルの作成",
	创建文件夹: "フォルダーの作成",
	"创建文件夹，整理资料库中的方案。": "フォルダーを作成し、ライブラリ内にソリューションを整理します。",
	创建项目: "プロジェクトの作成",
	删: "削除",
	删除: "削除",
	"删除 ": "削除",
	"删除 Hook？": "フックを削除しますか?",
	"删除 {0}": "{0}を削除します",
	"删除 {0} 行": "行 {0} を削除します",
	"删除会话及历史？": "セッションと履歴を削除しますか?",
	"删除供应商及其模型配置？": "サプライヤーとそのモデル構成を削除しますか?",
	删除全部队列项和历史: "すべてのキュー項目と履歴を削除します",
	删除内容: "コンテンツの削除",
	"删除子代理 ": "サブエージェントの削除",
	删除容器及其内容: "コンテナとそのコンテンツを削除します",
	删除已结束历史: "終了した履歴を削除します",
	删除待发送内容: "送信するコンテンツを削除します",
	"删除技能 {0}": "スキル {0} を削除します",
	"删除技能及目录？": "スキルとディレクトリを削除しますか?",
	删除文件夹: "フォルダーを削除します",
	"删除文件夹（含里面全部条目）": "フォルダーを削除します (フォルダー内のすべてのエントリを含む)",
	删除方案: "プランの削除",
	删除标记: "マークを削除",
	"删除模型组（模型保留）？": "モデル グループを削除します (モデルは保持されます)?",
	"删除模型配置？": "モデル構成を削除しますか?",
	删除此消息及之后内容: "このメッセージと後続のコンテンツを削除します",
	删除此轮及之后内容: "このラウンドとそれ以降のコンテンツを削除します",
	删除组: "グループの削除",
	"删除角色分配 {0}": "ロール割り当て {0} を削除します",
	删除记忆: "メモリの削除",
	删除连线: "接続を削除します",
	"删除选中元素（{0}）": "選択した要素 ({0}) を削除します",
	删除项目: "プロジェクトを削除します",
	"删除项目及会话记录？": "プロジェクトとセッションのレコードを削除しますか?",
	刷新: "更新",
	"刷新中…": "リフレッシュしています...",
	刷新人工任务: "ヒューマンタスクを更新します",
	刷新成果库: "結果ライブラリを更新します",
	刷新激活状态: "アクティブ化ステータスの更新",
	刷新笔记文件树: "メモ ファイル ツリーを更新します",
	刷新进程列表: "プロセスリストを更新します",
	刷新队列: "キューを更新します",
	前置: "プレフィックス",
	剪切: "カット",
	加入队列: "キューに参加します",
	加粗: "太字",
	"加载 {0} 失败：{1}": "{0} のロードに失敗しました: {1}",
	加载中: "読み込み中",
	"加载中...": "読み込み中...",
	"加载中…": "読み込み中...",
	"加载失败：": "読み込みに失敗しました:",
	"加载失败：{0}": "読み込みに失敗しました: {0}",
	加载技能: "スキルをロードしています",
	"加载技能 · {0}": "スキルを読み込み中 · {0}",
	加载类型: "読み込みタイプ",
	助手回复: "アシスタントの応答",
	勾选后从成果库移除: "チェック後に結果ライブラリから削除します",
	匹配器: "マッチャー",
	"匹配这些主机的请求将直连，不经过 HTTP 代理；命令工具按同一份规则写入 NO_PROXY。 多个规则用英文逗号分隔。": "これらのホストに一致するリクエストは、HTTP プロキシを経由せずに直接接続されます。コマンド ツールは、同じルールに従って NO_PROXY を書き込みます。複数のルールはカンマで区切られます。",
	单次: "シングル",
	"单次 (single)": "シングル",
	"单次 · {0}": "シングル · {0}",
	单步调试: "シングルステップのデバッグ",
	"单步运行中…": "シングルステップ...",
	卸载: "アンインストール",
	"卸载插件及目录？": "プラグインとディレクトリをアンインストールしますか?",
	历史: "履歴",
	"压缩保留最近 Step 数": "圧縮では最新のステップ番号が保持されます",
	压缩后: "圧縮後",
	压缩未完成: "圧縮が完了していません",
	原上下文已保留: "元のコンテキストが保持されています",
	"原上下文已保留 · {0}": "元のコンテキストが保持されています · {0}",
	原始配置: "元の構成",
	"原文已变化或暂未加载，无法准确定位。": "元のテキストが変更されているか、まだロードされていないため、正確に見つけることができません。",
	"原模型「{0}」已不可用，已改用「{1}」": "元のモデル \"{0}\" は使用できなくなったため、\"{1}\" に置き換えられました",
	去登录: "ログインに移動",
	参数: "パラメータ",
	双击打开: "ダブルクリックして開きます",
	双击文本预览: "テキストプレビューをダブルクリックします",
	"发现新版本 v": "新しいバージョン v が見つかりました",
	"发现新版本 v{0}": "新しいバージョン v{0} が見つかりました",
	"发现新版本 v{0}，点击下载": "新しいバージョン v{0} が見つかりました。クリックしてダウンロードしてください",
	"发现新版本 v{0}，点击打开下载页": "新しいバージョン v{0} が見つかりました。クリックしてダウンロード ページを開きます",
	发现新版本时会在顶部显示提示条: "新しいバージョンが見つかったときに上部にツールチップを表示します",
	发送: "送信",
	取消: "キャンセル",
	取消下载: "ダウンロードをキャンセル",
	取消任务: "タスクをキャンセルします",
	取消固定右侧栏: "右サイドバーの固定を解除する",
	取消固定左侧栏: "左側の列の固定を解除します",
	"取消失败：{0}": "キャンセルに失敗しました: {0}",
	取消收藏: "お気に入りをキャンセルする",
	"取消收藏：{0}": "コレクションをキャンセル: {0}",
	"取消暴露为 Agent 工具": "エージェントとして非公開ツール",
	取消更新: "更新をキャンセルします",
	取消置顶: "ピン留めを解除",
	"取消运行 {0}": "{0} の実行をキャンセルします",
	"取消选择 {0}": "{0}の選択を解除します",
	"只属于「{0}」的记忆 — 模型在会话里读它，你在这里整理它。": "\"{0}\" のみに属するメモリ — モデルはセッションでメモリを読み取り、ここで整理します。",
	"只改变背景板，聊天区、输入栏和控件保持中性。": "背景パネルのみが変更され、チャット領域、入力フィールド、およびコントロールはニュートラルのままです。",
	可用模式: "利用可能なモード",
	可用至: "利用可能",
	"可选。填写 PEM 根证书路径后，模型请求以它为信任根，并以 SSL_CERT_FILE、NODE_EXTRA_CA_CERTS 等变量注入 MCP 与命令工具；留空则使用系统信任链。": "オプション。 PEM ルート証明書パスを入力した後、モデルはそれを信頼のルートとして要求し、SSL_CERT_FILE や NODE_EXTRA_CA_CERTS などの変数を MCP およびコマンド ツールに挿入します。空白のままにすると、システムの信頼チェーンが使用されます。",
	"可选：自然语言格式说明": "オプション: 自然言語形式の説明",
	右侧工具: "右側のツール",
	右侧工具栏: "右ツールバー",
	合并: "マージ",
	"合并多个输入，取首个有效值。": "複数の入力を結合し、最初の有効な値を取得します。",
	"同一主题在两种模式下保持不同的明暗气质。": "同じテーマが 2 つのモードで異なる明暗の品質を維持します。",
	同步项目: "プロジェクトの同期",
	名称: "名前",
	名称不能包含路径分隔符: "名前にパス区切り文字を含めることはできません",
	"后端进程已停止响应（可能已崩溃）。请重启应用以恢复。": "バックエンド プロセスが応答を停止しました (クラッシュした可能性があります)。回復するにはアプリを再起動してください。",
	"向 Sub Agent 发送消息...": "サブエージェントにメッセージを送信します...",
	"向 {0} 发送了消息": "メッセージを {0} に送信しました",
	"向 {0} 发送消息失败": "{0} へのメッセージの送信に失敗しました",
	向下调整高度: "高さを下方向に調整します",
	"向供应商 API 发送的模型标识。": "モデル ID がベンダー API に送信されました。",
	向右调整宽度: "幅を右に調整",
	启动时自动检查更新: "起動時にアップデートを自動的に確認します",
	启用: "有効にする",
	"启用 generate_image 工具": "画像生成ツールを有効にする",
	启用了: "有効",
	"启用后 generate_image 工具才会上传工具集；未启用时调用会被拦截。": "generate_image ツールは、有効になった後にのみツール セットをアップロードします。有効になっていない場合、通話は傍受されます。",
	启用或关闭生图工具: "描画ツールを有効または無効にします",
	"启用技能 {0}": "スキル {0} を有効にします",
	启用推理预算: "推論バジェットを有効にする",
	"启用插件 {0}": "プラグイン {0} を有効にする",
	命中: "ヒットしました",
	命令: "コマンド",
	"命令 ": "コマンド",
	"命令 {0}": "コマンド {0}",
	"命令…（curl/git/ffmpeg 等）": "コマンド... (curl/git/ffmpeg など)",
	命令行: "コマンドライン",
	命令输出: "コマンド出力",
	回到子代理最新: "サブエージェントの最新の状態に戻る",
	回到最新: "最新に戻る",
	回到最新消息: "最新ニュースに戻る",
	回到编辑: "編集に戻る",
	回滚: "ロールバック",
	"固定 revision": "修正されたリビジョン",
	固定右侧栏: "右サイドバーを修正",
	固定左侧栏: "左列を修正",
	图标: "アイコン",
	图标色彩: "アイコンの色",
	图片: "画像",
	"图片加载失败：{0}": "画像の読み込みに失敗しました: {0}",
	"图片暂时取不到，重试": "画像を一時的に取得できません。もう一度お試しください。",
	图谱: "マップ",
	"在 LamTools 手机端输入此数字": "LamTools モバイル アプリにこの番号を入力してください",
	"在会话里让助手写下记忆，它就会出现在这里。": "アシスタントにセッションでメモリを書き込むように依頼すると、それがここに表示されます。",
	"在当前能力范围内自动批准（工作目录外仍会确认）": "現在の機能内で自動的に承認します (作業ディレクトリの外でも承認されます)",
	在线: "オンライン",
	"在聊天里说出你的想法，助手会一边问一边把方案写进「": "チャットであなたの考えを話すと、アシスタントが計画を「",
	在里面新建文件夹: "その中に新しいフォルダーを作成します",
	在里面新建记忆: "新しいメモリを作成します",
	处理中: "処理中",
	"处理中…": "処理中...",
	处理器类型: "プロセッサの種類",
	处理您的日常任务: "日々のタスクに取り組む",
	处理方式: "処理方法",
	备注: "備考",
	复位: "リセット",
	复制: "コピー",
	复制代码: "コードをコピー",
	复制回复: "返信をコピーします",
	复制失败: "コピーに失敗しました",
	"复制失败：当前环境无法访问剪贴板": "コピーに失敗しました: 現在の環境ではクリップボードにアクセスできません",
	"复制完整 ID": "完全な ID をコピーします",
	"复制完整会话 ID": "完全なセッション ID をコピーします",
	复制数字码: "数値コードをコピーします",
	复制消息: "メッセージをコピーします",
	复制路径: "パスをコピー",
	外观: "外観",
	外观模式: "外観モード",
	"外部搜索内核（subprocess / http）": "外部検索カーネル (サブプロセス/http)",
	多模态: "マルチモダリティ",
	"多模态（支持图片）": "マルチモダリティ (画像をサポート)",
	大纲: "概要",
	失败: "失敗",
	"如 AGENTS.md / CONTEXT.md": "AGENTS.md / CONTEXT.md など",
	"如 gpt-image-1 / flux 等，留空使用服务端默认": "gpt-image-1 / flux など、サーバーのデフォルトを使用するには空白のままにしてください",
	"如 my-skill（字母/数字/._-）": "私のスキルなど(文字/数字/._-)",
	"如需接入独立搜索工具（如 baidu-serp-api、SearXNG、openserp 等），在原始配置中扩展": "独立した検索ツール (baidu-serp-api、SearXNG、openserp など) にアクセスする必要がある場合は、元の構成で展開します。",
	"如：我的 DeepSeek": "例: 私の DeepSeek",
	委派子代理: "代理サブエージェント",
	"委派子代理：{0}": "委任サブエージェント: {0}",
	子代理: "サブエージェント",
	"子代理 (agent)": "サブエージェント (エージェント)",
	"子代理 {0}": "サブエージェント {0}",
	子代理委派策略: "サブエージェント委任ポリシー",
	子代理资源统计: "サブエージェントのリソース統計",
	子代理运行中: "サブエージェントが実行中です",
	"子代理运行中：{0}": "サブエージェントが実行中: {0}",
	子层: "サブレイヤ",
	子工作流: "サブワークフロー",
	子文档: "サブドキュメント",
	"字段，例如：": "フィールド、例:",
	字节读取完成: "バイト読み取りが完了しました",
	学习: "学習",
	"学习、探索、温习": "学び、探索し、復習する",
	学科: "件名",
	"安全网关已启动；LAN 使用 Noise 加密，公网连接通过自托管 Relay。": "セキュリティ ゲートウェイが起動しています。 LAN はノイズを使用して暗号化され、パブリック ネットワーク接続はセルフホスト型リレーを介して行われます。",
	安全边界: "セキュリティ境界",
	安装: "インストール",
	"安装中…": "インストール中...",
	安装依赖: "依存関係をインストールする",
	安装包约: "インストールパッケージについて",
	"安装完成后 Sunday 会自动重新打开。": "日曜日は、インストール完了後に自動的に再開されます。",
	安装成功: "インストールは成功しました",
	"安装成功：{0}": "インストールが成功しました: {0}",
	安装插件: "プラグインをインストールする",
	"完全编辑、自动批准，并允许访问工作目录外": "完全な編集、自動承認、および作業ディレクトリ外へのアクセスの許可",
	完全访问: "フルアクセス",
	完全访问已包含: "フルアクセスが含まれています",
	"完全访问模式会临时允许访问工作目录之外的路径。": "フルアクセス モードでは、作業ディレクトリの外部のパスへのアクセスが一時的に許可されます。",
	完成: "完了",
	完整归档: "完全なアーカイブ",
	"完整归档导出失败：{0}": "完全なアーカイブのエクスポートに失敗しました: {0}",
	"完整归档已保存：{0}": "完全なアーカイブが保存されました: {0}",
	"完整归档正在准备中，请稍候。": "完全なアーカイブを準備中です。お待ちください。",
	"官方发现与 Relay 必须登录": "公式ディスカバリと Relay にはログインする必要があります",
	官方模板: "公式テンプレート",
	定时任务: "スケジュール",
	"定时任务 › {0}": "スケジュールされたタスク › {0}",
	"定时任务 › 新建任务": "スケジュールされたタスク › 新しいタスクの作成",
	"定时任务是一句交给 Agent 的长期指令：到点它会自己开工，跑完把结果留在会话里。 点右上角「创建定时任务」，或直接在聊天里说「每天九点把 XX 做一遍」。": "スケジュールされたタスクは、エージェントに与えられる長期的な指示です。時間になるとエージェントは自動的に作業を開始し、完了すると結果がセッションに残ります。右上隅にある「スケジュールされたタスクを作成」をクリックするか、チャットで「毎日9時に○○をする」と直接言います。",
	定时任务模板: "スケジュールされたタスクのテンプレート",
	定时切换: "スケジュールされた切り替え",
	实时: "リアルタイム",
	字幕暗底: "字幕の暗い背景",
	"未能保存字幕暗底。": "字幕背景を保存できませんでした。",
	实时模式设置: "リアルタイムモードの設定",
	"实时模式下一次模型请求生效，不影响普通聊天。": "リアルタイムモードの次のモデルリクエストから適用され、通常のチャットには影響しません。",
	留空使用默认行为: "空欄にすると既定の動作になります",
	"无法读取实时模式设置。": "リアルタイムモードの設定を読み込めませんでした。",
	"无法保存实时模式设置。": "リアルタイムモードの設定を保存できませんでした。",
	实时预览: "ライブプレビュー",
	实测: "実測",
	审批: "承認",
	容器内没有可选元素: "コンテナーにはオプションの要素がありません",
	宽松: "緩い",
	密码: "パスワード",
	对话: "ダイアログ",
	导入: "インポート",
	"导入 JSON": "JSON をインポートする",
	"导入失败：{0}": "インポートに失敗しました: {0}",
	导入工作流: "インポートワークフロー",
	导出: "エクスポート",
	"导出失败（{0}）": "エクスポートに失敗しました ({0})",
	"导出失败：{0}": "エクスポートに失敗しました: {0}",
	将移除此处的: "ここで削除されます",
	"将丢弃：{items}。已完成的工具结果会保留，终止后不能继续。": "破棄されるもの：{items}。完了済みのツール結果は保持され、終了後は続行できません。",
	"尚未启动 Sub Agent": "サブエージェントはまだ起動されていません",
	"尚未生成配对码。": "ペアリング コードはまだ生成されていません。",
	尚未登录服务器账号: "サーバーアカウントにまだログインしていません",
	尚未评估: "まだ評価されていません",
	尚未连接: "まだ接続されていません",
	"尚未配对手机。": "電話機はまだペアリングされていません。",
	尝试: "試してください",
	就绪: "準備完了",
	局域网: "LAN",
	"局部图超过建议范围（{0} 节点 / {1} 条关系），已保持分页；当前布局在主线程分层计算。": "部分グラフは推奨範囲 ({0} ノード / {1} 関係) を超えており、ページングは維持されています。現在のレイアウトはメインスレッドで階層的に計算されます。",
	展开: "展開",
	搜索图层: "レイヤーを検索",
	没有匹配的图层: "一致するレイヤーがありません",
	吸附: "スナップ",
	辅助线: "ガイド",
	父级: "親",
	尺寸: "サイズ",
	宽度: "幅",
	高度: "高さ",
	填充: "フィル",
	内容适配: "内容に合わせる",
	固定值: "固定値",
	未设置: "未設定",
	最小: "最小",
	最大: "最大",
	背景透明度: "背景の不透明度",
	图片格式无法识别: "画像形式を認識できません",
	"SVG 不允许包含脚本": "SVG にスクリプトは含められません",
	"展开 ": "展開する",
	"展开 {0}": "{0}を展開します",
	"展开{0}分区": "{0} パーティションを展開します",
	展开全部会话: "すべてのセッションを展開します",
	"展开另外 {0} 个会话": "さらに {0} 個のセッションを展開します",
	展开最近会话: "最近の会話を展開する",
	展开运行详情: "実行の詳細を展開します",
	工作业务: "仕事のビジネス",
	工作区: "ワークスペース",
	"工作区域保持纯色，颜色只用于控件层级。": "作業領域を無地のままにし、色はコントロール レベルでのみ使用されます。",
	工作台: "ワークベンチ",
	"工作根目录：": "作業ルートディレクトリ:",
	工作模式列表: "動作モードリスト",
	工作模式详情: "作業モードの詳細",
	工作流: "ワークフロー",
	工作流不存在: "ワークフローが存在しません",
	工作流名称: "ワークフロー名",
	工作流对话: "ワークフローダイアログ",
	工作流有未保存修改: "ワークフローに保存されていない変更があります",
	工作流检查器: "ワークフローインスペクター",
	工作流画布: "ワークフローキャンバス",
	工作流画布操作: "ワークフローキャンバス操作",
	工作流缩略图: "ワークフローのサムネイル",
	工作流节点操作: "ワークフローノードの操作",
	工作流节点目录: "ワークフローノードディレクトリ",
	工作流触发器与激活: "ワークフローのトリガーとアクティブ化",
	工作流资源: "ワークフローリソース",
	工作流运行输入: "ワークフロー実行入力",
	工作流连线操作: "ワークフロー接続操作",
	工作流队列与历史: "ワークフローキューと履歴",
	工作环境: "作業環境",
	"工作环境：{0}": "作業環境: {0}",
	工作目录: "作業ディレクトリ",
	"工作目录外的读写与命令行访问会先征求你的确认，批准后本次执行。": "作業ディレクトリ外での読み取り、書き込み、およびコマンド ライン アクセスでは、最初に確認が求められ、承認後に実行されます。",
	工作目录外访问: "作業ディレクトリ外へのアクセス",
	"工作目录外访问设置保存失败，已回滚：{0}": "作業ディレクトリ外へのアクセス設定の保存に失敗したため、ロールバックされました: {0}",
	工作目录外需确认: "作業ディレクトリ外を確認する必要があります",
	工具: "ツール",
	"工具 {0} 不可用：请求了当前环境没有注册的工具。": "ツール {0} は使用できません: 現在の環境に登録されていないツールが要求されました。",
	工具不可用: "ツールが使用できません",
	"工具不可用：{0}": "ツールは使用できません: {0}",
	工具列表: "Tool list",
	工具执行前请求批准: "ツールの実行前に承認が要求されました",
	工具模式: "ツールモード",
	工具调用: "Tool call",
	工具集: "Toolset",
	左对齐: "left aligned",
	已中断: "中断",
	"已从此处创建分叉会话；仅复制对话历史，未复制工作区或运行时状态。": "ここからフォークされたセッションが作成されました。会話履歴のみがコピーされ、ワー​​クスペースやランタイム状態はコピーされません。",
	已保存: "保存済み",
	"已保存，重启后端后生效。": "保存されました。バックエンドの再起動後に有効になります。",
	"已保存：{0}": "Saved: {0}",
	"已保留本地修改，正在重试保存…": "ローカルの変更が保持されているため、保存を再試行しています...",
	已信任: "Trusted",
	已修改: "Modified",
	已停用: "無効です",
	"已停用。": "無効です。",
	已停用触发器: "Trigger disabled",
	已允许: "許可されています",
	已关闭: "終了",
	已创建任务: "Task created",
	"已创建：{0}": "Created: {0}",
	"已删除此轮及之后的对话；文件与成果保持不变。": "このラウンドとその後の会話は削除されました。ファイルと結果は変更されません。",
	"已加入队列：{0}": "キューに登録されました: {0}",
	已压缩: "圧縮",
	"已发布 v": "公開済み v",
	已取消: "キャンセル済み",
	"已取消完整归档导出。": "完全なアーカイブのエクスポートがキャンセルされました。",
	已取消暴露: "露出がキャンセルされました",
	已取消队列运行: "キューの実行がキャンセルされました",
	已启用: "Enabled",
	已复制: "コピーされました",
	"已复制 {0} 个元素": "{0} 個の要素がコピーされました",
	"已复制完整会话 ID": "完全なセッション ID がコピーされました",
	已失联: "連絡が途絶えました",
	已完成: "完了",
	"已完成|已失败|已中断|已取消": "完了|失敗|中断|キャンセルされました",
	"已导入：{0}": "インポートされました: {0}",
	"已导出工作流 JSON": "ワークフロー JSON がエクスポートされました",
	"已导出：{0}": "Exported: {0}",
	已就绪: "準備完了",
	"已就绪 · 已配置密钥": "準備完了 · キーが設定されました",
	已开启: "有効",
	已截断: "切り詰められました",
	已打开: "すでに開いています",
	已收藏: "お気に入り",
	"已新增触发器，请填写配置后保存。": "新しいトリガーが追加されました。設定を入力して保存してください。",
	"已是最新版本（v": "すでに最新バージョン (v",
	"内部测试版，已跳过应用内更新检查（请用 update-constant.ps1 更新）": "内部テスト版のため、アプリ内更新はスキップされます（update-constant.ps1 で更新してください）。",
	已暂停: "一時停止",
	"已暂停（单步）": "一時停止中 (シングルステップ)",
	已暴露: "公開されました",
	"已暴露：{0}": "公開されました: {0}",
	"已替换并激活。": "置き換えられ、アクティブ化されました。",
	已替换并激活触发器: "トリガーが置き換えられ、アクティブ化されました",
	已标记: "フラグが立てられました",
	"已添加 {0} 个目录": "{0} ディレクトリが追加されました",
	"已添加节点：{0}": "ノードが追加されました: {0}",
	"已清理 {0} 个队列/历史项": "{0} 個のキュー/履歴アイテムがクリアされました",
	"已激活。": "すでにアクティブ化されています。",
	已激活触发器: "トリガーがアクティブになりました",
	已登录: "すでにログインしています",
	已禁用: "無効です",
	已移除: "削除されました",
	"已粘贴 {0} 个元素": "{0} 個の要素が貼り付けられました",
	已获取: "取得しました",
	已设为默认模型: "すでにデフォルトのモデルとして設定されています",
	已评估但未通过: "評価されましたが失敗しました",
	"已读取：{0}": "読み取り: {0}",
	"已调用{0}个工具…": "{0} ツールが呼び出されました...",
	已跳过: "スキップされました",
	已运行: "すでに実行中です",
	已连接: "接続されました",
	已退出: "終了しました",
	已选: "選択済み",
	已选中容器: "コンテナが選択されました",
	"已通过，掌握{0}": "合格、マスター済み {0}",
	已配对移动设备: "モバイルデバイスがペアリングされました",
	已配对设备: "デバイスがペアリングされました",
	"已配置（留空保持原密钥）": "Already configured (leave blank to keep the original key)",
	已采用远端版本: "リモートバージョンが採用されました",
	"已重命名：{0}": "名前が変更されました: {0}",
	已锁定区域: "Region locked",
	布局: "レイアウト",
	带输入运行: "Run with input",
	常量: "定数",
	常量值: "Constant value",
	"并发 {0}": "同時実行性 {0}",
	并发上限: "同時実行制限",
	库根: "クガン",
	应用: "適用",
	建议: "提案",
	建议模型: "推奨モデル",
	"建议模型 {0}": "推奨モデル {0}",
	开启: "有効",
	"开启后生成设备身份和一次性六位数字配对码。": "Generate device identity and one-time six-digit pairing code after turning it on.",
	开启手机控制: "携帯電話制御を有効にする",
	开启网格吸附: "グリッド スナップを有効にする",
	开始: "開始",
	开始使用: "はじめに",
	"开始前需要配置一个模型供应商，让 Agent 能思考与回复。": "Before starting, you need to configure a model provider so that the Agent can think and reply.",
	"开始时间（可选）": "開始時刻 (オプション)",
	开始配置: "構成の開始",
	开工: "Start work",
	引导: "ブート",
	引擎: "Engine",
	引用: "Reference",
	"引用外部工作流，iterate 控制执行模式": "Reference to external workflow, iterate controls execution mode",
	归到文件夹: "フォルダーに戻る",
	归属此账号的设备: "このアカウントに属するデバイス",
	"当主模型为文本模型且需要理解图片/视频等附件时，能力提示词会引导主 Agent 用此模型委派 sub_agent 查看。仅显示已声明": "メイン モデルがテキスト モデルで、写真/ビデオなどの添付ファイルを理解する必要がある場合、能力プロンプト ワードにより、メイン エージェントがこのモデルを使用してサブエージェントに表示を委任するように指示されます。宣言されたもののみを表示",
	当前主题: "現在のトピック",
	当前会话: "現在のセッション",
	当前会话可临时切换: "The current session can be temporarily switched",
	当前会话说明: "現在のセッションの説明",
	"当前使用内置默认：{0}": "現在、組み込みのデフォルトを使用しています: {0}",
	当前供应商: "Current supplier",
	"当前全局基线：{0}": "現在のグローバル ベースライン: {0}",
	当前六位数字配对码: "現在の 6 桁のペアリング コード",
	当前六位配对码: "現在の 6 桁のペアリング コード",
	"当前内核：{0}": "現在のコア: {0}",
	当前显示: "現在表示されています",
	"当前未配置 Relay，手机无法仅凭数字码发现这台电脑；请先配置远程中转服务。": "Relay is not currently configured, and the mobile phone cannot discover this computer based on the digital code alone;最初にリモートリレーサービスを設定してください。",
	"当前来源：全局配置": "現在のソース: グローバル構成",
	"当前来源：内置默认（未配置全局 guide）": "Current source: built-in default (global guide not configured)",
	"当前来源：继承全局 / 内置默认（未配置项目级 guide）": "Current source: inherited global/built-in default (no project-level guide configured)",
	"当前来源：项目配置": "現在のソース: プロジェクト構成",
	当前桌面工作环境: "現在のデスクトップ作業環境",
	当前模型组: "現在のモデルグループ",
	当前模式: "Current mode",
	当前模式由插件提供: "現在のモードはプラグインによって提供されています",
	"当前步骤：第 {0} 步，{1}，{2}": "現在のステップ: ステップ {0}、{1}、{2}",
	"当前没有 checklist": "現在チェックリストはありません",
	当前没有可分叉的会话: "現在フォーク可能なセッションはありません",
	当前没有可回退的会话: "There are currently no sessions to roll back",
	"当前没有可用的项目，无法打开文件": "There are currently no projects available and the file cannot be opened.",
	当前没有可编辑的会话: "現在編集可能なセッションはありません",
	当前没有排队运行: "現在キューに入れられた実行はありません",
	"当前没有项目覆盖，沿用全局基线；同名任务类型新增项目规则后将由项目覆盖。当前生效 {0} 条。": "There is currently no project coverage, and the global baseline will be used; after a new project rule is added to the task type with the same name, it will be covered by the project. {0} 個のアイテムが現在有効です。",
	当前版本: "現在のバージョン",
	"当前版本与软件更新（优先读取官网更新清单，官网不可达时回退 GitHub Releases）。": "Current version and software updates (priority is given to reading the official website update list, and falling back to GitHub Releases when the official website is unreachable).",
	"当前环境不支持拖拽安装（请使用 Release URL 粘贴安装）": "The current environment does not support drag-and-drop installation (please use Release URL to paste and install)",
	当前环境不支持文件导出: "File export is not supported in the current environment",
	当前环境不支持文件选择: "File selection is not supported in the current environment",
	当前环境不支持附件选择: "Attachment selection is not supported in the current environment",
	"当前笔记没有保存处理，修改仍保留。": "The current note has not been saved and the modifications are still retained.",
	当前组: "現在のグループ",
	"当前继承全局有效策略：{0}": "Currently inheriting the global effective policy: {0}",
	当前计划: "現在の計画",
	当前账号: "現在のアカウント",
	"当前选择：{0}": "現在の選択: {0}",
	当前配对码: "現在のペアリング コード",
	当前队列: "現在のキュー",
	当前项目: "現在のプロジェクト",
	"当前项目没有本地覆盖。": "The current project has no local overrides.",
	"当前项目覆盖：{0}": "現在のプロジェクトの対象範囲: {0}",
	"当前项目还没有可用会话。新建会话后即可开始工作。": "There are no sessions available for the current project.新しいセッションを作成して作業を開始します。",
	当前默认状态: "現在のデフォルト状態",
	待你选择: "あなたの選択を待っています",
	待处理: "保留中",
	待处理项: "保留中のアイテム",
	待定: "保留中",
	待审核: "レビュー保留中",
	待接入: "アクセスを待機しています",
	待评定: "評価保留中",
	待配置: "構成する必要があります",
	"待配置 · 缺少 API Key": "構成する必要があります · API キーがありません",
	循环: "ループ",
	"循环 (loop)": "ループ",
	必填: "必須",
	"必须与所选供应商的 API 基础 URL 一致。": "Must match the selected vendor's API base URL.",
	快捷操作: "クイック操作",
	快速开始: "クイックスタート",
	思索: "思考",
	思考: "思考",
	"思考中…": "考え中...",
	"思考了{0}s": "{0} の考え",
	思考了一会: "しばらく考え中",
	思考模式: "思考モデル",
	思考等级: "思考レベル",
	思考等级选项: "レベルのオプションについて考える",
	恢复: "回復",
	"恢复 {0}": "{0} を復元",
	恢复到成果库: "結果ライブラリに復元",
	恢复默认: "既定に戻す",
	"想了解什么？": "何を知りたいですか?",
	"想如何整理笔记…": "メモを整理する方法...",
	"想学什么…": "何を学びたいですか...",
	成员: "メンバー",
	成果: "結果",
	成果列表: "結果リスト",
	成果库: "結果ライブラリ",
	成果筛选: "結果のフィルタリング",
	"我想学{0}，给我讲一下": "{0} について学びたいので、教えてください。",
	"或粘贴 GitHub Release URL：": "または、GitHub リリース URL を貼り付けます。",
	截止: "期限",
	"所选目录在工作区之外，已保留绝对路径": "The selected directory is outside the workspace and the absolute path has been reserved",
	手动: "マニュアル",
	手动触发无需排程: "スケジュールなしの手動トリガー",
	手动运行: "手動で実行します",
	"手机做方案，电脑开工：方案先存在手机上，桌面端导入后即可核对并开始执行。 自动送达（账号直传）尚未接入，先用导出／导入这一步。": "携帯電話で計画を立て、コンピュータで作業を開始: 計画は最初に携帯電話に保存され、デスクトップにインポートされた後に確認および実行できます。自動配信(アカウント直接転送)はまだ接続されていません。最初にエクスポート/インポートのステップを使用してください。",
	手机控制: "モバイル",
	"手机控制命令将在桌面 Tauri 运行时启用": "デスクトップ Tauri の実行中にモバイル コントロール コマンドが有効になります",
	"手机控制命令将在桌面 Tauri 运行时启用。": "デスクトップ Tauri の実行中に電話制御コマンドが有効になります。",
	手机控制未能启动: "携帯電話制御の開始に失敗しました",
	"手机提交数字码后，Relay 只解析连接元数据；真正的配对认证和会话数据仍通过 Noise 加密隧道完成。": "携帯電話がデジタル コードを送信した後、Relay は接続メタデータのみを解析します。実際のペアリング認証とセッション データは、依然としてノイズ暗号化トンネルを通じて完了します。",
	"手机端还没有接入记忆目录：在会话里让助手用记忆工具整理，或连上桌面端在这里浏览。": "携帯電話はまだメモリ ディレクトリに接続していません。アシスタントにメモリ ツールを使用してセッション内で整理するか、デスクトップに接続してここを参照するように依頼してください。",
	手机配对: "携帯電話のペアリング",
	打开: "開く",
	"打开 ": "開く",
	"打开 {0}": "{0} を開きます",
	"打开 {0} 的项目记忆": "{0} のプロジェクト メモリを開きます",
	"打开「{0}」失败：{1}": "「{0}」を開けませんでした: {1}",
	"打开会话 {0}": "セッション {0} を開きます",
	打开右侧面板: "右側のパネルを開きます",
	"打开后阻止系统进入空闲休眠（手动睡眠、合盖休眠不受影响），长任务不会被中断。": "開いた後、システムがアイドル スリープに入るのを防ぎ (手動スリープと閉じたスリープは影響を受けません)、長時間のタスクは中断されません。",
	"打开后，模型的提问卡超过 5 分钟无人回答，会按「用户跳过」回传，本轮继续往下走。 需要你授权的审批卡不受影响，会一直等你处理。": "開始後、モデルの質問カードに 5 分以上誰も回答しない場合、「ユーザー スキップ」が返され、現在のラウンドが続行されます。あなたの承認が必要な承認カードは影響を受けず、あなたの処理を待っています。",
	"打开完整设置（账号与设备）": "完全な設定 (アカウントとデバイス) を開く",
	打开工作区: "ワークスペースを開く",
	打开左侧会话栏: "左側の会話バーを開く",
	"打开快捷操作，当前模式 {0}": "ショートカット操作を開く、現在のモード {0}",
	打开文件夹: "フォルダーを開く",
	"打开文件夹 {0}": "フォルダー {0} を開きます",
	打开的工作流: "ワークフローを開く",
	"打开笔记 {0}": "メモ {0} を開きます",
	打开视窗: "ウィンドウを開く",
	打开账号与设备: "アカウントとデバイスを開く",
	打开附件失败: "添付ファイルを開けませんでした",
	"打开附件选择器失败：{0}": "添付ファイル セレクターを開けませんでした: {0}",
	"打开项目 {0}": "プロジェクト {0} を開きます",
	执行: "実行",
	"执行 Python 脚本，并通过端口传递变量。": "Python スクリプトを実行し、ポート経由で変数を渡します。",
	执行中: "実行中",
	执行前显示给用户的状态文字: "実行前にユーザーに表示されるステータス テキスト",
	"执行动作？": "アクションを実行しますか?",
	执行步骤: "ステップの実行",
	"执行进度：{0}": "実行の進行状況: {0}",
	扩展: "拡張子",
	扩展提示: "拡張機能プロンプト",
	"扩展自身的审批等级与 hard block 由各自的管理入口负责。": "拡張機能自体の承認レベルとハード ブロックは、それぞれの管理ポータルによって処理されます。",
	"扫描中…": "スキャン中...",
	扫描目录: "ディレクトリをスキャンします",
	批准: "承認されました",
	技能: "スキル",
	"技能加载后 Agent 应遵循的完整指引……": "スキルのロード後にエージェントが従うべき完全なガイドライン...",
	把这份方案交给当前会话执行: "このプランを現在のセッションに渡して実行します",
	折叠: "折りたたむ",
	"折叠 {0}": "{0}を折りたたむ",
	"折叠{0}分区": "{0} パーティションを折りたたむ",
	折叠最近会话: "最近の会話を折りたたむ",
	拍摄一张新照片: "新しい写真を撮ります",
	拒绝: "拒否",
	"拖动 {0} 模块排序": "{0} モジュールをドラッグして並べ替えます",
	拖动排序: "ドラッグして並べ替えます",
	拖动调整宽度: "ドラッグして幅を調整します",
	拖动调整宽高: "ドラッグして幅と高さを調整します",
	拖动调整高度: "ドラッグして高さを調整します",
	"拖拽 .zip 文件到此处安装": ".zip ファイルをここにドラッグ アンド ドロップしてインストールします",
	拖拽到这里上传: "ここにドラッグ アンド ドロップしてアップロードします",
	指令: "コマンド",
	"指令…": "コマンド...",
	指标: "インジケーター",
	按供应商: "サプライヤー別",
	按供应商分类的模型: "サプライヤー別のモデル",
	"按修改时间（新到旧）": "変更時刻順 (新しいものから古いものへ)",
	按名称: "名前による",
	"按工作流 input_params 传入": "ワークフローに従って input_params を渡します",
	"按条件选择后续分支。": "後続の分岐を条件付きで選択します。",
	按清单使用工具: "リストのツールを使用する",
	按状态筛选: "ステータスによるフィルター",
	按类型筛选: "タイプによるフィルター",
	按组: "グループ別",
	按组分类的模型: "グループ別のモデル",
	"按组新增模型时必须填写 API 基础 URL": "グループごとに新しいモデルを追加する場合、API ベース URL を入力する必要があります",
	按角色筛选: "ロールによるフィルター",
	"按计划运行任务，或在需要时随时执行。": "タスクをスケジュールに従って実行するか、必要に応じていつでも実行します。",
	"换个关键词再试。": "キーワードを変更して再試行してください。",
	换个关键词试试: "キーワードを変更してみてください",
	排队: "キューイング",
	消息发送: "メッセージ送信",
	直接引导: "すぐガイドする",
	"Enter 发送方式": "Enter の送信方法",
	"打开时直接按 Enter 会把消息立即交给当前回合；关闭时直接按 Enter 先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种。会话空闲时两个键都开新回合，两个键都不会改动已排队的项。": "オンにすると Enter でメッセージを現在のターンへすぐ渡します。オフにすると Enter は入力キューに入り、現在のターン終了後に順番に送られます。Ctrl+Enter は常に逆の動作です。セッションが待機中のときはどちらのキーも新しいターンを開始し、どちらのキーも待機中の項目には触れません。",
	"Enter 直接引导": "Enter ですぐガイドする",
	"当前：Enter 直接引导，Ctrl+Enter 排队": "現在：Enter はすぐガイド、Ctrl+Enter はキュー",
	"当前：Enter 排队，Ctrl+Enter 直接引导": "現在：Enter はキュー、Ctrl+Enter はすぐガイド",
	"会话正在运行时发送消息的去向：直接引导会把消息立即交给当前回合；排队会先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种，且两个键都不会改动已排队的项。": "セッション実行中にメッセージを送る先の設定：「すぐガイドする」は現在のターンへ即時に渡します。「キューイング」は入力キューに入り、現在のターン終了後に順番に送られます。Ctrl+Enter は常に逆の動作になり、どちらのキーも待機中の項目には触れません。",
	"排队项，可拖拽调整顺序": "キュー項目（ドラッグで並べ替え）",
	拖拽调整顺序: "ドラッグで並べ替え",
	"排队失败：{0}": "キューイングに失敗しました: {0}",
	"排除的默认上下文文件（except）": "除外されたデフォルトのコンテキスト ファイル (例外)",
	接口类型: "インターフェイスの種類",
	无匹配结果: "一致する結果がありません",
	部署名称: "デプロイ名",
	填写服务商控制台中的部署名称: "プロバイダーの管理画面に表示されるデプロイ名を入力",
	需填写接口地址: "エンドポイントの入力が必要",
	请将接口地址中的占位符替换为实际值: "API アドレスのプレースホルダーを実際の値に置き換えてください",
	请填写部署名称: "デプロイ名を入力してください",
	接口类型与适配参数: "インターフェースのタイプと適応パラメータ",
	"接收 {0} 消息失败": "{0} メッセージの受信に失敗しました",
	"接收工作流输入。": "ワークフロー入力を受信します。",
	控件: "コントロール",
	控制: "コントロール",
	"控制文件操作的默认范围；更高风险的规则仍由 Sunday 强制执行。": "ファイル操作を制御するためのデフォルトのスコープ。リスクの高い規則は日曜日まで引き続き施行される。",
	"控制新会话的默认权限；当前任务可以在输入框中临时调整。": "新しいセッションのデフォルトの権限を制御します。現在のタスクは入力ボックスで一時的に調整できます。",
	"控制模型能看到哪些工具，以及工具在思索 / 执行模式下的暴露方式。": "モデルに表示されるツールと、ツールが思考/実行モードでどのように公開されるかを制御します。",
	"控制过程行前的常规、运行与完成图标；等待和错误仍使用状态色。": "プロセスラインの前にある通常、実行、および完了のアイコンを制御します。 wait と error では引き続きステータス カラーが使用されます。",
	推理: "推論",
	推理预算: "推論予算",
	"描述（description）": "説明",
	提交: "送信",
	"提交中…": "送信中...",
	"提交数据必须是 JSON 对象": "送信されたデータは JSON オブジェクトである必要があります",
	"提交数据必须是有效 JSON": "送信されたデータは有効な JSON である必要があります",
	"提交数据（JSON）": "データの送信 (JSON)",
	提示文本: "プロンプトテキスト",
	提示文本不能为空: "プロンプトテキストを空にすることはできません",
	提问: "質問する",
	提问自动继续: "質問は自動的に続行されます",
	插件: "プラグイン",
	"插件 = 工具 / 技能 / Hooks / MCP 的统一安装单元。内置插件可禁用、不可卸载；每个插件按平台分类（通用 / 桌面端专用 / 移动端专用），本机只列出适用的部分。": "プラグイン = ツール/スキル/フック/MCP の統合インストール単位。組み込みプラグインは無効にすることができ、アンインストールすることはできません。各プラグインはプラットフォーム (ユニバーサル/デスクトップ固有/モバイル固有) ごとに分類されており、該当する部分のみがここにリストされています。",
	"插件与 MCP": "プラグインと MCP",
	"插件与 MCP 的 hard block 不能从此页解除。": "プラグインと MCP のハード ブロックをこのページから解除できません。",
	更多插件: "その他のプラグイン",
	在分屏中打开: "分割表示で開く",
	在右侧分屏中打开: "右側の分割表示で開く",
	在下方分屏中打开: "下側の分割表示で開く",
	插件分区: "プラグインパーティション",
	插件功能不可用: "プラグイン機能は使用できません",
	插件未返回有效数据: "プラグインは有効なデータを返しませんでした",
	"插件目录或 .zip 路径": "プラグイン ディレクトリまたは .zip パス",
	"插值）": "補間)",
	"插入 Callout": "吹き出しの挿入",
	"插入 Mermaid 图": "人魚図の挿入",
	插入代码块: "コードブロックを挿入",
	插入公式: "数式を挿入",
	插入引用: "参照を挿入",
	插入表格: "テーブルの挿入",
	搜索: "検索",
	"搜索 {0}": "{0}を検索",
	"搜索不可用：{0}": "検索は利用できません: {0}",
	"搜索中…": "検索中...",
	"搜索了{0}次": "{0} 回検索されました",
	"搜索了{0}次…": "{0} 回検索されました...",
	"搜索任务、插件或文件": "タスク、プラグイン、またはファイルを検索します",
	搜索供应商: "サプライヤーの検索",
	搜索内容: "コンテンツの検索",
	"搜索名称、分类或说明": "名前、カテゴリ、または説明を検索します",
	"搜索名称、路径或来源…": "名前、パス、またはソースを検索します...",
	搜索工作区索引: "ワークスペースインデックスの検索",
	搜索工具: "検索ツール",
	搜索成果库: "検索結果ライブラリ",
	"搜索插件未启用。到「插件」页启用 websearch 后可用。": "検索プラグインが有効になっていません。 「プラグイン」ページでウェブ検索を有効にすると利用可能になります。",
	搜索服务响应正常: "検索サービスは正常に応答します",
	搜索模型: "モデルの検索",
	搜索模型组: "モデルグループの検索",
	搜索模式: "検索モード",
	搜索结果: "検索結果",
	搜索节点: "検索ノード",
	搜索范围: "検索範囲",
	搜索记忆: "メモリの検索",
	搜索资料库: "ライブラリの検索",
	搜索项目: "項目の検索",
	搜索项目和会话: "プロジェクトとセッションを検索する",
	撤回: "撤回",
	撤销: "元に戻す",
	撤销后设备立即失去访问权限: "取り消し後、デバイスはすぐにアクセスを失います。",
	"撤销（Ctrl/Cmd+Z）": "元に戻す (Ctrl/Cmd+Z)",
	操作: "操作",
	操作失败: "操作が失敗しました",
	"操作失败：{0}": "操作が失敗しました: {0}",
	支持推理: "推論のサポート",
	"支持注释（JSONC），保存后即时生效。": "コメント (JSONC) をサポートしており、保存後すぐに有効になります。",
	"收到了 {0} 的消息": "{0} からメッセージを受信しました",
	收藏: "コレクション",
	"收藏：{0}": "コレクション: {0}",
	收起: "折りたたむ",
	"收起 ": "折りたたむ",
	"收起 {0}": "{0}を折りたたむ",
	收起会话: "セッションを折りたたむ",
	收起计划: "計画を折りたたむ",
	收起运行详情: "実行の詳細を折りたたむ",
	放大对话: "会話を拡大する",
	放弃: "諦める",
	放弃修改: "変更を放棄します",
	"放弃未保存的修改？": "未保存の変更を破棄しますか?",
	放弃本地修改并采用远端版本: "ローカルの変更を放棄し、リモート バージョンを採用する",
	"敏感路径（如 .env、SSH 凭据）写入和编辑仍会阻断。": "機密パス (.env、SSH 認証情報など) の書き込みと編集は依然としてブロックされます。",
	教学示意图: "ティーチング図",
	教学配图: "絵を教える",
	数据: "データ",
	整理: "整理する",
	记忆位置: "記憶の保存場所",
	按项目浏览方案: "プロジェクト別に計画を表示",
	方案操作: "計画の操作",
	资料库分类: "ライブラリの分類",
	知识: "ナレッジ",
	项目资料: "プロジェクト資料",
	文件: "ファイル",
	"文件 {0}": "ファイル {0}",
	"文件 · ": "ファイル ·",
	文件名: "ファイル名",
	"文件名（如 TEAM_RULES.md）": "ファイル名(TEAM_RULES.mdなど)",
	文件夹: "フォルダー",
	文件夹名: "フォルダー名",
	文件夹名称: "フォルダー名",
	文件改动: "ファイルの変更",
	"文件结束 · ": "ファイルの終わり ·",
	文件缺失: "ファイルがありません",
	文件边界: "ファイル境界",
	文本: "テキスト",
	文本操作: "テキスト操作",
	文本记录: "テキストレコード",
	文本颜色: "文字の色",
	"文本（不支持图片）": "テキスト (画像はサポートされていません)",
	文档: "ドキュメント",
	文档大纲: "ドキュメントのアウトライン",
	文档知识: "ドキュメントの知識",
	斜体: "斜体",
	新任务: "新規タスク",
	新会话将从这里开始: "ここで新しいセッションが開始されます",
	新会话默认: "新しいセッションのデフォルト",
	"新供应商需要填写名称和 API Key": "新しいサプライヤーは名前と API キーを入力する必要があります",
	新增: "新規",
	"新增 Hook": "新しいフックを追加",
	"新增 {0} 行": "{0} 行を追加しました",
	"新增一个模式后，就可以设置它能使用的工具。": "新しいモードを追加した後、使用できるツールを設定できます。",
	新增供应商: "新しいサプライヤーを追加",
	新增模型: "新しいモデルを追加",
	新增模式: "新しいモード",
	新增第一条角色分配: "最初のロール割り当てを追加します",
	新增触发器: "新しいトリガーを追加します",
	新建: "新規",
	新建任务: "新しいタスクを作成する",
	新建会话: "新規会話",
	新建定时任务: "新しいスケジュールされたタスクを作成する",
	新建工作流: "新しいワークフローを作成する",
	新建技能: "新しいスキルを作成する",
	新建文件夹: "新しいフォルダーを作成します",
	"新建文件夹…": "新しいフォルダーを作成します...",
	新建方案: "新しいスキームを作成する",
	新建模型组: "新しいモデルグループを作成します",
	新建节点: "新しいノードを作成します",
	新建记忆: "新しいメモリを作成する",
	新建项目: "新規プロジェクト",
	方案: "プラン",
	方案传输: "スキーム転送",
	方案名称: "スキーム名",
	"方案就绪后才能开工 — 在聊天里对助手说\"可以开工了\"，它会更新方案状态": "プランの準備ができるまで、プランを開始できません — チャットでアシスタントに「開始する準備ができました」と言うと、プランのステータスが更新されます",
	方案编辑: "スキームの編集",
	方案阅读: "スキームの読み取り",
	无依赖: "依存関係はありません",
	无多模态模型: "マルチモーダル モデルがありません",
	无工具: "ツールがありません",
	无序列表: "順序なしリスト",
	无技能: "スキルがありません",
	"无法创建模型组 {0}": "モデル グループ {0} を作成できません",
	"无法打开学习会话，请重试": "学習セッションを開けません。もう一度お試しください。",
	"无法打开：{0}": "開けません: {0}",
	无法显示: "表示できません",
	"无法更新连线：端口类型不兼容或端口不存在": "接続を更新できません: ポートタイプに互換性がないか、ポートが存在しません",
	"无法读取文本：{0}": "テキストを読み取れません: {0}",
	"无法连接服务器：{0}": "サーバーに接続できません: {0}",
	"无法连接：端口类型不兼容或端口不存在": "接続できません: 互換性のないポートタイプまたはポートが存在しません",
	无钩子: "フックがありません",
	无需压缩: "圧縮は必要ありません",
	日: "日",
	日出渐变: "日の出のグラデーション",
	日历: "カレンダー",
	日历触发器需要时间: "カレンダーのトリガーに時間がかかります",
	日历频率: "カレンダーの頻度",
	日志: "ログ",
	日期: "日付",
	时区: "タイムゾーン",
	时间: "時間",
	"时间 {0}": "時間 {0}",
	映射: "マッピング",
	"显式替换现有激活，并固定到当前 revision": "既存のアクティベーションを明示的に置き換え、現在のリビジョンに固定します",
	显示名称: "表示名",
	显示已移除: "ディスプレイが削除されました",
	显示更早的过程: "古いプロセスを表示します",
	显示模块: "ディスプレイモジュール",
	晨会摘要: "朝礼の概要",
	晨宵: "朝と夕方",
	智能: "インテリジェンス",
	智能体: "エージェント",
	"智能体目标…": "エージェントのターゲット...",
	"暂不可用：{0}": "一時的に利用できません: {0}",
	暂停: "一時停止",
	"暂停工作流，等待人工批准或拒绝。": "ワークフローは手動による承認または拒否の保留中一時停止されました。",
	暂无: "まだありません",
	暂无上下文: "コンテキストなし",
	暂无上下文统计: "コンテキスト統計がまだありません",
	暂无会话: "まだセッションがありません",
	"暂无内容，创建一个开始。": "コンテンツがまだありません。最初にコンテンツを作成してください。",
	"暂无可显示的 Sub Agent 事件。": "表示するサブエージェント イベントがありません。",
	暂无可添加的模型: "追加するモデルはまだありません。",
	暂无可用工具: "利用可能なツールはまだありません",
	暂无可用数据: "利用可能なデータはまだありません",
	暂无可用模型: "利用可能なモデルはまだありません",
	"暂无可用模型，可手动输入模型 ID": "利用可能なモデルはまだありません。モデル ID を手動で入力できます",
	暂无已登记项目: "まだプロジェクトが登録されていません",
	"暂无已登记项目。": "登録されたプロジェクトはまだありません。",
	"暂无已移除的成果。": "結果はまだ削除されていません。",
	暂无待处理任务: "保留中のタスクはまだありません",
	"暂无消息，发送一个任务。": "まだメッセージがありません。タスクを送信してください。",
	"暂无笔记关系。": "ノート関係はまだありません。",
	"暂无符合筛选条件的成果。": "現在、フィルター条件を満たす結果はありません。",
	暂无节点: "まだノードがありません",
	"暂无触发器。新增后可配置手动或定时入口。": "まだトリガーがありません。追加後、手動またはスケジュールされた入場を設定できます。",
	"暂无资源统计。": "リソース統計がまだありません。",
	"暴露为 Agent 工具": "エージェントツールとして公開",
	更新: "アップデート",
	"更新 v{0} 已下载并校验，点击安装": "アップデート v{0} がダウンロードされ、確認されました。クリックしてインストールしてください",
	更新于: "更新日",
	更新任务清单: "タスクリストを更新します",
	更新定时任务失败: "スケジュールされたタスクの更新に失敗しました",
	"更新模型标识、能力和运行参数。": "モデルの識別、機能、および動作パラメータを更新します。",
	更新计划: "計画の更新",
	"更新连接信息，已有密钥不会被覆盖。": "接続情報を更新します。既存のキーは上書きされません。",
	替换并激活: "置換してアクティブ化する",
	最低思考强度: "最小の思考強度",
	"最低思考强度 {0}": "最小思考強度 {0}",
	最后一个: "最後",
	最多运行次数: "最大実行数",
	最大化: "最大化",
	最大并发: "最大同時実行数",
	最大输出: "最大出力",
	最大运行次数: "最大実行数",
	"最大运行次数（可选）": "最大実行数 (オプション)",
	最大迭代: "最大反復回数",
	最小化: "最小化",
	"最小间隔（秒）": "最小間隔 (秒)",
	最新版本: "最新バージョン",
	最近: "最近",
	"最近一次 {0}": "最新の {0}",
	最近任务: "最近のタスク",
	最近打开: "最近オープンしました",
	最近项目: "最近のプロジェクト",
	最高思考强度: "最高の思考強度",
	"最高思考强度 {0}": "最高の思考強度 {0}",
	有序列表: "順序付きリスト",
	有效期至: "まで有効",
	有新版本可用: "新しいバージョンが利用可能です",
	有未保存修改: "未保存の変更があります",
	有未保存的修改: "未保存の変更があります",
	服务器: "サーバー",
	"服务器地址必须使用 HTTP 或 HTTPS": "サーバー アドレスは HTTP または HTTPS を使用する必要があります",
	服务器地址格式无效: "サーバーアドレスの形式が無効です",
	"服务器未返回有效的桌面 Node": "サーバーが有効なデスクトップ ノードを返しませんでした",
	"服务器请求失败（{0}）": "サーバーリクエストが失敗しました ({0})",
	服务器账号: "サーバーアカウント",
	服务器返回了无效的登录凭据: "サーバーが無効なログイン資格情報を返しました",
	服务地址: "サービスアドレス",
	未上报: "報告されていません",
	未上报缓存: "キャッシュが報告されませんでした",
	未保存: "保存されていません",
	未关联供应商: "サプライヤーが関連付けられていません",
	未分组: "グループ化されていません",
	"未发现任何 Hook。点击「新增 Hook」创建事件钩子，或切换到「原始配置」手写 JSON。": "フックが見つかりません。 「フックの追加」をクリックしてイベントフックを作成するか、「オリジナル構成」に切り替えてJSONを手動で記述します。",
	"未发现任何 Skill。点击「新建技能」创建，或将 SKILL.md 放入技能目录（桌面端为": "スキルが見つかりません。 「新しいスキル」をクリックして作成するか、SKILL.mdをスキルディレクトリ(デスクトップの場合)に置きます。",
	未发现新目录: "新しいディレクトリが見つかりません",
	未启用: "有効になっていません",
	未命中: "欠落しました",
	未命名定时任务: "名前のないスケジュールされたタスク",
	未命名工作流: "名前のないワークフロー",
	未命名来源: "名前のないソース",
	未命名节点: "名前のないノード",
	未命名运行: "名前のない実行",
	未命名项目: "名前のない項目",
	"未安装 RAG 插件；可尝试兼容搜索": "RAG プラグインがインストールされていません。互換性検索を試してください",
	未找到匹配的项目或会话: "一致するプロジェクトまたはセッションが見つかりません",
	"未找到对应笔记，无法导航。": "対応するメモが見つからないため、移動できません。",
	"未找到该消息（可能已被删除或属于子会话）": "メッセージが見つかりませんでした (削除されたか、サブセッションに属している可能性があります)",
	"未找到：{0}": "見つかりません: {0}",
	未指定: "指定されていません",
	未提供命令: "コマンドが提供されていません",
	"未提取到正文摘要。": "テキストの概要が抽出されませんでした。",
	未检查: "チェックされていません",
	未激活: "アクティブ化されていません",
	未登录: "ログインしていません",
	未知: "不明",
	未知命令: "不明なコマンドです",
	未知触发方式: "不明なトリガーメソッドです",
	未获取: "取得できませんでした",
	"未获得收益 · ": "特典は受け取れません ·",
	"未记录任务内容。": "タスクの内容が記録されません。",
	未设置事件: "イベントが設定されていません",
	未设置时间: "時間が設定されていません",
	"未设置（可在设置中调整）": "未設定 (設定で調整可能)",
	未运行: "実行されていません",
	未连接到搜索服务: "検索サービスに接続されていません",
	未选择: "未選択",
	未配置: "未構成",
	"未配置（使用内置兜底：{0}）": "未構成 (内蔵カバーを使用: {0})",
	"未回答的子代理提问 {count} 个": "未回答のサブエージェント質問 {count} 件",
	未完成的步骤: "未完了のステップ",
	"本地 zip 路径": "ローカル zip パス",
	本地目录: "ローカルディレクトリ",
	本机: "ネイティブ",
	"本机命令工具使用的 shell": "ネイティブ コマンド ツールで使用されるシェル",
	本机身份: "ネイティブ ID",
	本轮产出: "このラウンドの出力",
	"机器内存不足导致本轮中断时，Sunday 会说明原因，并写明「可用内存大于多少就自动继续」； 内存回来后在同一会话自动开新一轮接着做，最多连续 3 次。你自己先发了新消息时不再自动继续。": "マシンのメモリ不足により現在のラウンドが中断されると、Sunday はその理由を説明し、「利用可能なメモリが利用可能なメモリより大きい場合は自動的に続行します」と表示します。記憶が復元されると、同じセッションで新しいラウンドが自動的に開かれ、最大 3 回まで継続されます。最初に新しいメッセージを送信しても、自動的に続行されなくなります。",
	权限: "権限",
	"权限偏好保存失败：{0}": "権限設定を保存できませんでした: {0}",
	权限审批: "権限の承認",
	"权限审批与输入框保持一致；工具清单由“工具模式”管理。": "権限の承認は入力ボックスと一致しています。ツールリストは「ツールモード」で管理します。",
	权限审批选项: "権限承認オプション",
	"权限模式保存失败，已回滚：{0}": "権限モードの保存に失敗しました。ロールバックされました: {0}",
	条件: "条件",
	条关系: "関係",
	条用户指令: "ユーザーコマンド",
	来源: "ソース",
	来自子代理: "サブエージェントから",
	松开以安装: "インストールするリリース",
	松开鼠标上传附件: "マウスを放して添付ファイルをアップロードします",
	极光渐变: "オーロラグラデーション",
	极高: "最大",
	构建稳定的工作流程: "安定したワークフローを構築する",
	查看: "ビュー",
	"查看 git 差异": "git diff を表示する",
	"查看 git 状态": "git ステータスの表示",
	查看全文: "全文表示",
	"查看其余 ": "残りを表示",
	"查看其余 {0} 步": "残りの {0} ステップを表示します",
	查看发布说明: "リリース ノートを表示する",
	查看官方文档: "公式ドキュメントを表示する",
	标准: "標準",
	标准输出: "標準出力",
	标记: "マーク",
	标题: "タイトル",
	"标题（name）": "タイトル(名前)",
	框架: "フレーム",
	"框架.{0}": "フレーム。{0}",
	桌面端专用: "デスクトップのみ",
	"档位 全局档": "ギアグローバルファイル",
	"档位 项目档": "ファイルプロジェクトファイル",
	"检查中…": "チェック中...",
	"检查失败：": "チェックに失敗しました:",
	检查更新: "アップデートを確認する",
	"检查最近 24 小时的代码与数据变更，识别运行错误、数据丢失与权限越界等风险，并附代码位置与修复建议。": "過去 24 時間のコードとデータの変更を確認し、実行エラー、データ損失、権限違反などのリスクを特定し、コードの場所と修復の提案を添付します。",
	检查连接: "接続を確認してください",
	"检测到版本冲突，但无法读取远端版本：{0}": "バージョンの競合が検出されましたが、リモート バージョンを読み取ることができません: {0}",
	"检测到版本冲突，远端版本暂不可读取": "バージョンの競合が検出されました。リモート バージョンは一時的に読み取れません",
	森林渐变: "森のグラデーション",
	棱镜渐变: "プリズムグラデーション",
	模型: "モデル",
	"模型 ID": "モデルID",
	"模型、MCP、命令工具、网页抓取与搜索、插件安装、软件更新下载的出口流量都将经此代理； 应用界面内的网页（渲染层）跟随系统代理设置。留空时这些流量直连，不读取系统环境变量。 本机地址（localhost、127.0.0.1、::1）始终直连。": "モデル、MCP、コマンド ツール、Web クローリングと検索、プラグインのインストール、およびソフトウェア アップデートのダウンロードのエクスポート トラフィックはすべてこのプロキシを経由します。アプリケーション インターフェイスの Web ページ (レンダリング層) は、システムのプロキシ設定に従います。空白のままにすると、これらのフローは直接接続され、システム環境変数は読み取られません。ローカル アドレス (localhost、127.0.0.1、::1) は常に直接接続されます。",
	模型与供应商: "モデル",
	"模型与供应商、外观主题、工具权限等应用配置。": "モデル、外観、ツールの権限などのアプリ設定。",
	模型与思考参数: "モデルと思考パラメータ",
	"模型与思考强度：{0} {1}": "モデルと思考の強度: {0} {1}",
	模型分类方式: "モデルの分類方法",
	"模型分类方式保存失败，已回滚：{0}": "モデル分類メソッドは保存に失敗したため、ロールバックされました: {0}",
	"模型列表加载失败，可手动输入": "モデルリストのロードに失敗しました。手動で入力できます。",
	"模型可同时存在于多个组；删除组不会删除模型。": "モデルは同時に複数のグループに存在できます。グループを削除してもモデルは削除されません。",
	模型已创建并加入分组: "モデルが作成され、グループに追加されました",
	模型已删除: "モデルが削除されました",
	模型已更新: "モデルが更新されました",
	模型已添加: "モデルが追加されました",
	"模型指令…": "モデルコマンド...",
	模型数量: "モデルの数",
	模型组: "モデルグループ",
	模型组列表: "モデルグループリスト",
	模型组已创建: "モデルグループが作成されました",
	模型组已删除: "モデルグループが削除されました",
	模型组已更新: "モデルグループが更新されました",
	模型组成员: "モデルグループメンバー",
	模型组成员已更新: "モデルグループのメンバーが更新されました",
	模型组空状态: "モデルグループが空のステータス",
	模型组详情: "モデルグループの詳細",
	模型能力: "モデルの機能",
	模型选项: "モデルオプション",
	模型配置: "モデル構成",
	模式: "モード",
	模式名: "スキーマ名",
	"模式名不能为空，已取消保存": "スキーマ名を空にすることはできません。保存はキャンセルされました",
	"模式名重复：{0}，已取消保存": "重複したスキーマ名: {0}、保存がキャンセルされました",
	模式说明: "モードの説明",
	模板: "テンプレート",
	模板入口: "テンプレートエントリ",
	横向分布: "水平分布",
	横向滚动表格: "水平スクロールテーブル",
	橙色: "オレンジ",
	次: "回",
	次数: "回",
	"次调用 ·": "呼び出し ·",
	"欢迎使用 Sunday": "日曜日へようこそ",
	正在: "現在",
	"正在下载 v{0}…": "{0} をダウンロード中...",
	"正在下载…": "ダウンロード中...",
	正在下载更新: "アップデートをダウンロードしています",
	"正在保存…": "保存中...",
	"正在保存项目更改…": "プロジェクトの変更を保存しています...",
	"正在停止…": "停止しています...",
	"正在准备完整归档，请稍候…": "完全なアーカイブを準備しています。お待ちください...",
	"正在创建…": "作成中...",
	正在刷新进程列表: "プロセスリストを更新しています",
	"正在加载…": "読み込み中...",
	正在加载历史消息: "履歴メッセージをロードしています",
	"正在加载工具模式…": "ツールモードをロード中...",
	"正在加载成果库…": "結果ライブラリをロードしています...",
	正在加载更早消息: "古いメッセージをロードしています",
	"正在加载笔记…": "メモをロードしています...",
	正在压缩上下文: "コンテキストを圧縮しています",
	正在同步: "同期中",
	"正在回答…": "応答中...",
	正在处理: "処理中",
	"正在安装…": "インストール中...",
	正在安装更新: "アップデートをインストールしています",
	"正在打开…": "開いています...",
	"正在检查…": "チェック中...",
	"正在生成配对码…": "ペアリング コードを生成しています...",
	"正在读取 Sub Agent 记录...": "サブエージェント レコードを読み取り中...",
	"正在读取…": "読み取り中...",
	"正在读取后台进程…": "バックグラウンドプロセスを読み取り中...",
	"正在读取定时任务…": "スケジュールされたタスクを読み取り中...",
	"正在读取文本…": "テキストを読んでいます...",
	"正在读取记忆…": "メモリを読み取り中...",
	"正在读取资料库…": "ライブラリを読み取り中...",
	"正在读取项目…": "項目を読み取り中...",
	正在输出: "出力中",
	正常: "通常",
	正文: "テキスト",
	"正在运行或已暂停的子代理 {count} 个": "実行中または一時停止中のサブエージェント {count} 件",
	此容器: "このコンテナ",
	"此操作不可撤销，将": "この操作は元に戻すことができません。",
	"此文件将交给系统默认应用处理。": "このファイルは、処理のためにシステムのデフォルト アプリケーションに渡されます。",
	此模块暂不可用: "このモジュールは一時的に使用できません",
	此模块未启用: "このモジュールは有効になっていません",
	此电脑: "このコンピュータ",
	此节点: "このノード",
	此节点暂不支持可视化配置: "このノードは現在、ビジュアル構成をサポートしていません",
	步: "ステップ",
	步骤: "手順",
	"步：": "ステップ:",
	每: "すべて",
	"每 {0} 秒": "{0} 秒ごと",
	每天: "毎日",
	"每天 {0}": "毎日{0}",
	每月: "毎月",
	"每月 {0} 日 {1}": "毎月 {0} 日 {1}",
	"每月日期必须是 1 到 31": "毎月の日は 1 ~ 31 である必要があります",
	每月第几天: "月の日",
	每次新建: "毎回新規",
	已创建任务的项目与固定会话不可更换: "作成済みタスクのプロジェクトと固定セッションは変更できません。",
	"原固定会话未确认，可保留绑定或改为每次新建": "元の固定セッションを確認できませんでした。元の設定を保持するか、毎回新規セッションに変更できます。",
	"处理失败，可移除后重新添加": "添付ファイルを利用できません。削除してもう一度追加してください。",
	每行一个: "1 行に 1 つ",
	"每隔（秒）": "(秒)ごと",
	水平居中: "水平方向に中央揃え",
	"汇总昨天以来的会话进展、完成事项与待跟进项，生成不超过 6 条的口述摘要。只读分析，不改动文件。": "セッションの進行状況、完了した項目、昨日以降のフォローアップ項目を要約し、6 項目以内の口頭要約を生成します。読み取り専用の分析。ファイルは変更されません。",
	汇聚: "集約",
	"汇聚具名输入并收集为对象。": "名前付き入力を集約し、オブジェクトに収集します。",
	"没有匹配「{0}」的结果 — 换个关键词，或切到「全部」看看其他范围": "「{0}」に一致する結果はありません — キーワードを変更するか、「すべて」に切り替えて他の範囲を表示してください",
	没有匹配的供应商: "一致するサプライヤーがありません",
	没有匹配的文件: "一致するファイルがありません",
	没有匹配的模型: "一致するモデルがありません",
	没有匹配的模型组: "一致するモデル グループがありません",
	没有匹配的模式: "一致するパターンがありません",
	没有匹配的节点: "一致するノードがありません",
	没有匹配的项目: "一致するアイテムがありません",
	没有匹配结果: "一致する結果がありません",
	没有可切换的插件模式: "切り替えるプラグイン モードがありません",
	没有找到匹配的工具: "一致するツールが見つかりません",
	没有正在登记的后台进程: "バックグラウンドプロセスが登録されていません",
	没有长期后台进程: "長期的なバックグラウンドプロセスはありません",
	"注入优先级（越小越靠前）": "インジェクション優先度(小さいほど優先度が高くなります)",
	注入到上下文的提示文本: "ヒントテキストがコンテキストに挿入されました",
	注册: "登録",
	注释: "コメント",
	"注释.{0}": "コメント。{0}",
	浅色: "明るい色",
	浅色从: "明るい色",
	"浅色使用象牙白承载石墨标记，暗色反转为石墨底与象牙标记。": "明るい色はグラファイト マークを運ぶためにアイボリー ホワイトを使用し、暗い色はグラファイト ベースとアイボリー マークに反転されます。",
	"浅色使用雾蓝到奶油白，暗色使用墨绿到蓝黑背景，其他界面层保持中性。": "明るい色にはフォグブルーからクリームホワイト、暗い色には濃い緑から青黒の背景を使用し、他のインターフェイスレイヤーはニュートラルに保ちます。",
	浅色开始时间: "ライトカラー開始時間",
	测试: "テスト",
	测试失败: "テストが失敗しました",
	测试超时: "テストがタイムアウトしました",
	测试通过: "テストに合格しました",
	浏览: "参照",
	"浏览…": "参照…",
	"浏览了{0}个目录": "{0} ディレクトリを参照しました",
	"浏览了{0}个目录…": "{0} ディレクトリが参照されました...",
	浮梦: "浮かぶ夢",
	海洋渐变: "オーシャングラデーション",
	消息附件: "メッセージ添付ファイル",
	淡灰: "ライトグレー",
	深色: "ダーク",
	深色从: "暗い色から",
	深色开始时间: "ダークスタート時間",
	添加: "追加",
	"添加一个 OpenAI Compatible 或其他模型供应商": "OpenAI 互換または他のモデルのプロバイダーを追加する",
	添加一条简短说明: "短い説明を追加します",
	添加供应商: "サプライヤーの追加",
	添加到: "に追加",
	添加到当前会话: "現在のセッションに追加",
	添加到收藏: "お気に入りに追加",
	添加到文件夹: "フォルダーに追加",
	添加已有模型: "既存のモデルを追加",
	添加模型: "モデルの追加",
	"添加现有模型，或创建一个新模型": "既存のモデルを追加するか、新しいモデルを作成します",
	"添加节点…": "ノードを追加します...",
	"添加节点：{0}": "ノードを追加: {0}",
	添加计划: "プランの追加",
	添加附件: "添付ファイルを追加",
	清单: "リスト",
	清理历史: "履歴をクリア",
	"清理失败：{0}": "クリーンアップに失敗しました: {0}",
	清空全部: "すべてクリア",
	清除: "クリア",
	"清除“全部工具”后，可以单独选择需要开放的工具。": "[すべてのツール] をクリアした後、開く必要があるツールを個別に選択できます。",
	清除搜索: "検索をクリア",
	清除节点目录搜索: "ノードディレクトリ検索をクリアします",
	渐变角度: "勾配角度",
	温度: "温度",
	激活: "アクティブ化",
	"激活会固定当前工作流 revision": "アクティブ化すると、現在のワークフロー リビジョンが固定されます",
	"激活失败：{0}": "アクティブ化に失敗しました: {0}",
	"激活状态刷新失败：{0}": "アクティブ化ステータスの更新に失敗しました: {0}",
	"灰线：未上报缓存": "灰色の線: キャッシュが報告されません",
	灰色区压缩: "グレー領域の圧縮",
	灵感构思: "インスピレーションを与えるアイデア",
	"点击“生成配对码”开始配对。": "[ペアリング コードの生成] をクリックしてペアリングを開始します。",
	"点击选项直接提交；也可以写下你的处理方式，回车或点「发送」。": "直接送信するオプションをクリックします。処理方法を書き留めて Enter キーを押すか、「送信」をクリックすることもできます。",
	"点此申请 API key": "API キーを申請するにはここをクリックしてください",
	"然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。": "次に、計画実行プロセスに従って、目標とステップを現在のセッションのリストにロードし、段階的に作業を開始します。",
	"然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工；方案文件的更新写回它原来的位置。": "次に、計画実行プロセスに従って、現在のセッションのリストに目標とステップをロードし、徐々に作業を開始します。計画ファイルの更新は元の場所に書き戻されます。",
	版本不符: "バージョンの不一致",
	版本信息: "バージョン情報",
	"版本；切换后立即生效。": "バージョン;切り替え直後から有効になります。",
	状态: "ステータス",
	"状态消息 (可选)": "ステータスメッセージ (オプション)",
	"状态：{0}": "ステータス: {0}",
	生图: "RAW画像",
	"生成 {0}": "{0} を生成します",
	生成中: "生成中",
	生成图片: "画像の生成",
	生成工具输入: "ツール入力の生成",
	生成配对码: "ペアリングコードの生成",
	"用 LamTools 手机端查看会话、继续任务并处理审批。Core 仍只监听本机地址。": "LamTools モバイルを使用して、会話を表示し、タスクを続行し、承認を処理します。 Core は依然としてローカル アドレスのみをリッスンします。",
	用一句话说明要怎么处理: "何をすべきかを一文で説明してください",
	"用于侧边栏中的项目辨识。": "サイドバーでの項目の識別に使用されます。",
	用户: "ユーザー",
	用户上传: "ユーザーのアップロード",
	用户名: "ユーザー名",
	用户指令导航: "ユーザーコマンドナビゲーション",
	用户消息: "ユーザーメッセージ",
	电脑: "コンピューター",
	画布元素: "キャンバス要素",
	画布元素操作: "Canvas 要素の操作",
	画布布局工具: "キャンバスレイアウトツール",
	界面: "外観",
	界面密度: "インターフェース密度",
	界面语言: "表示言語",
	留空不限: "空白のままにする制限はありません",
	留空以保留现有密钥: "既存のキーを保持するには空白のままにしてください",
	留空时使用目录名称: "空のままにした場合はディレクトリ名を使用します",
	"留空时直连；填写后使用 http://127.0.0.1:端口。": "空白のままにした場合は直接接続。入力後に http://127.0.0.1: ポートを使用します。",
	登录: "ログイン",
	"登录 / 账号": "ログイン/アカウント",
	"登录后在手机上配对，这里会列出已配对的设备。": "ログイン後、電話機でペアリングします。ペアリングされたデバイスがここにリストされます。",
	"登录状态与已配对的设备。": "ペアリングされたデバイスのログインステータス。",
	的: "の",
	"的模型。": "のモデル。",
	"目录 ": "ディレクトリ",
	"目录名 + frontmatter name": "ディレクトリ名 + フロントマター名",
	"目录路径（工作区相对或绝对）": "ディレクトリ パス (ワークスペースの相対または絶対)",
	目标: "ターゲット",
	目标与待发送输入: "送信されるターゲットと入力",
	相关设置: "関連設定",
	相册: "フォトアルバム",
	相机: "カメラ",
	知识关系: "知識の関係",
	知识图谱: "ナレッジグラフ",
	知识层级: "知識階層",
	知道了: "分かりました",
	"确定删除“{0}”及其内部 {1} 个元素？此操作不可撤销。": "'{0}' とその中の {1} 要素を削除してもよろしいですか?この操作は元に戻すことができません。",
	确认: "確認",
	确认删除: "削除の確認",
	确认放弃修改: "変更を中止することを確認します",
	确认清理: "クリーンアップの確認",
	确认清理队列: "クリーンアップキューを確認します",
	确认移除: "削除を確認します",
	"确认（{0}秒）": "確認({0}秒)",
	禁止: "禁止されています",
	"禁用技能 {0}": "スキル {0} が無効になりました",
	"禁用插件 {0}": "プラグイン {0} を無効にする",
	离线: "オフライン",
	秒: "秒",
	移出组: "グループから移動します",
	移动: "移動",
	移动端专用: "モバイルのみ",
	移动端快捷操作: "モバイル端末でのクイック操作",
	移动设备: "モバイルデバイス",
	移除: "削除",
	"移除 {0}": "{0} を削除",
	移除计划: "プランを削除します",
	移除记录: "レコードを削除します",
	"移除进程 ": "プロセスを削除します",
	"空值表示无条件；表达式不满足时，下游会跳过。": "null 値は無条件を意味します。式が満たされない場合、下流はスキップされます。",
	空闲: "待機",
	"窗口（秒）": "ウィンドウ (秒)",
	立即安装: "今すぐインストール",
	端口: "ポート",
	笔记: "メモ",
	笔记关系图: "ノート関係図",
	笔记关联: "ノートの関連付け",
	笔记助手: "ノートアシスタント",
	笔记库: "ノートライブラリ",
	笔记总体关系图: "メモの全体関係図",
	笔记文件树: "ノートファイルツリー",
	笔记来源: "メモのソース",
	笔记节点: "ノートノード",
	第: "いいえ。",
	"第 {0} / {1} 项": "アイテム {0}/{1}",
	"第 {0} 条用户指令，共 {1} 条": "ユーザー コマンド {0}/合計 {1}",
	"第 {0} 条角色分配必须选择建议模型。": "ロール割り当て {0} は提案されたモデルを選択する必要があります。",
	"第 {0} 条角色分配的任务类型不能为空。": "ロール割り当て {0} のタスク タイプを空にすることはできません。",
	"第 {0} 条角色分配的最低思考强度不能高于最高思考强度。": "ロール {0} に割り当てられる最小思考強度は、最大思考強度より高くすることはできません。",
	"第 {0} 行": "行 {0}",
	"第 {0}/{1} 段": "段落 {0}/{1}",
	等待: "待機中",
	等待中: "待機中",
	等待事件: "イベントを待機",
	等待你的选择: "あなたの選択を待っています",
	"等待外部事件后继续执行。": "実行を続行する前に、外部イベントを待ってください。",
	等待选择: "選択を待機しています",
	等待回答: "回答待ち",
	策略: "戦略",
	"策略作用于工作流运行；被限制的运行会进入可重试暂停态，不占用执行槽。": "ポリシーはワークフローの実行に適用されます。制限された実行は再試行可能な一時停止状態になり、実行スロットを占有しません。",
	筛选资料: "リソースを絞り込む",
	筛选资料库: "ライブラリを絞り込む",
	"管理 web_search 工具使用的搜索引擎内核与网络代理，保存到 websearch 插件配置后即时生效。": "web_search ツールによって使用される検索エンジン コアとネットワーク プロキシを管理します。これは、websearch プラグイン構成に保存するとすぐに有効になります。",
	"管理事件钩子。未信任的 Hook 不会执行，需在此审核后启用。": "管理イベントフック。信頼できないフックは実行されないため、このレビュー後に有効にする必要があります。",
	管理你的知识: "知識を管理する",
	管理定时任务: "スケジュールされたタスクを管理する",
	"管理已发现的 Skills，禁用后不会出现在斜杠命令中；新建技能写入用户级技能目录，Agent 按需 load_skill 调取。": "検出されたスキルを管理します。無効にすると、スラッシュ コマンドには表示されなくなります。新しいスキルはユーザーレベルのスキルディレクトリに書き込まれ、エージェントはオンデマンドでload_skillを呼び出します。",
	"管理已安装的插件，开关它们带来的界面与工具。": "インストールされているプラ​​グインを管理し、プラグインが提供するインターフェイスとツールを切り替えます。",
	"管理模型接入、供应商配置与默认模型选择。": "モデルへのアクセス、サプライヤー構成、およびデフォルトのモデル選択を管理します。",
	管理目标: "管理対象",
	类型: "タイプ",
	"类型 {0}": "{0} と入力します",
	粉色: "ピンク",
	粘贴: "貼り付け",
	"粘贴失败：当前环境无法读取剪贴板": "貼り付けに失敗しました: 現在の環境ではクリップボードを読み取ることができません",
	系统: "システム",
	系统打开: "システムがオープンしました",
	"系统提示词…": "システム プロンプト ワード...",
	索引可用: "インデックスが利用可能です",
	索引异常: "インデックス例外",
	索引未检查: "インデックスがチェックされていません",
	紧凑: "コンパクト",
	紫色: "紫",
	紫蓝渐变: "紫と青のグラデーション",
	红色: "赤",
	纯文本: "プレーンテキスト",
	"纯色层级更安静，并以清晰实线边界维持长期工作的可读性。": "単色レベルは静かで、明確な実線の境界線で長期作業でも可読性を維持します。",
	纵向分布: "垂直分布",
	终止进程: "プロセスを終了します",
	"终止进程 ": "プロセスを終了します",
	"终止这个回合？": "このターンを終了しますか？",
	结束: "終了",
	结果: "結果",
	"结果上限 limit（默认 5，1-20）": "結果の上限値 (デフォルトは 5、1 ~ 20)",
	结论: "結論",
	"给 Sunday 发消息...": "Sunday にメッセージ...",
	"给 Sunday 发送任务...": "タスクを日曜日に送信します...",
	"继承全局策略：{0}": "グローバル ポリシーの継承: {0}",
	"继承全局（当前：{0}）": "グローバルの継承 (現在: {0})",
	继续编辑: "編集を続行します",
	"继续问…": "質問を続けてください...",
	绿色: "緑",
	缓存: "キャッシュ",
	缓存命中率: "キャッシュヒット率",
	"缓存（": "キャッシュ (",
	编排: "オーケストレーション",
	编辑: "編集",
	"编辑 {0}": "{0}を編集します",
	编辑供应商: "サプライヤーの編集",
	编辑右侧面板布局: "右パネルのレイアウトを編集",
	编辑定时任务: "スケジュールされたタスクを編集する",
	编辑工作流: "ワークフローの編集",
	编辑待发送内容: "送信するコンテンツを編集します",
	编辑文件: "ファイルを編集",
	编辑条件: "条件の編集",
	编辑模型: "モデルの編集",
	编辑消息: "メッセージを編集",
	编辑笔记全文: "メモの全文を編集します",
	编辑节点: "ノードの編集",
	编辑连线条件: "接続条件の編集",
	缺少可打开的附件标识: "開くことができる添付ファイルの識別子がありません",
	缺少可读取的文本路径: "読み取り可能なテキストパスがありません",
	网关: "ゲートウェイ",
	网关运行中: "ゲートウェイが実行中です",
	网格吸附已关闭: "グリッド スナップがオフになっています",
	网格吸附已开启: "グリッドスナップがオンになっています",
	网格视图: "グリッドビュー",
	置顶: "ピン留め",
	置顶会话: "固定された会話",
	置顶项目: "ピン留めされたアイテム",
	翻译: "翻訳",
	耗时: "時間がかかる",
	"耗时 ": "時間がかかる",
	"耗时 {0} s": "{0} 秒かかりました",
	"耗时 —": "時間がかかる —",
	聊天: "チャット",
	聚焦选中: "フォーカスが選択されました",
	"背景板 / 侧边栏": "背景/サイドバー",
	能力: "アビリティ",
	能力分类: "能力分類",
	"能力的模型。保存到": "機能のモデル。に保存する",
	自动: "自動",
	自动检查: "自動チェック",
	"自动模式按 WSL → Git Bash → PowerShell 的顺序选择可用 shell；手动选择的 shell 不可用时也会按此顺序回退。": "自動モードでは、使用可能なシェルが WSL → Git Bash → PowerShell の順序で選択されます。手動で選択したシェルが使用できない場合も、この順序でフォールバックします。",
	"自动继续的内存阈值（GB）": "自動続行のメモリしきい値 (GB)",
	"自动继续的内存阈值（GB）：可用内存 = 物理内存 + 页面文件还能分配的量。调高更保守，但要等更久。": "自動継続のメモリしきい値 (GB): 利用可能なメモリ = 物理メモリ + ページ ファイルがまだ割り当てることができる量。上げるとより控えめになりますが、時間がかかります。",
	"自动（内置声明）": "自動 (組み込み宣言)",
	自定义: "カスタム",
	"自定义工作流节点。": "カスタム ワークフロー ノード。",
	自定义接口: "カスタムインターフェイス",
	自定义证书: "カスタム証明書",
	自检: "セルフテスト",
	"自迭代 (loop)": "自己反復 (ループ)",
	节流: "スロットリング",
	"节流 {0}s": "{0} をスロットリングしています",
	节点: "ノード",
	"节点 {0} · 画布元素 {1}": "ノード {0} · キャンバス要素 {1}",
	节点分类: "ノードの分類",
	节点参数: "ノードパラメータ",
	节点已对齐: "ノードが整列しています",
	节点已横向分布: "ノードは水平に分散されています",
	节点已纵向分布: "ノードは垂直に分散されています",
	节点标题: "ノードのタイトル",
	节点目录: "ノードディレクトリ",
	节点目录筛选: "ノード ディレクトリのフィルタリング",
	"英 {0} 美 {1}": "英国 {0} 米国 {1}",
	"范围 {0}-{1} 行": "範囲 {0}-{1} 行",
	"范围进度，尚未独立评估": "スコープの進行状況、独立して評価されていません",
	草稿: "ドラフト",
	莓果渐变: "ベリーグラデーション",
	"莓紫、灰蓝与青绿的横向渐变。": "ラズベリーパープル、グレーブルー、ターコイズ色の水平グラデーション。",
	获取网页: "Web ページの取得",
	"获取网页 {0}": "Web ページ {0} を取得します",
	蓝色: "青",
	行: "OK",
	行内代码: "インラインコード",
	"补齐缺少的端口（": "不足しているポートが完了しました (",
	表单说明: "フォームの説明",
	表格: "テーブル",
	覆盖: "上書き",
	"规则会统一追加到 sub_agent 调用纪律之后。任务类型匹配时，为主 Agent 提供建议的子代理类型、模型与思考强度范围。": "ルールは、サブエージェントが規律を呼び出した後に均一に追加されます。タスク タイプが一致すると、メイン エージェントには、推奨されるサブエージェント タイプ、モデル、および思考強度の範囲が提供されます。",
	视图切换: "ビューの切り替え",
	视觉: "ビジョン",
	角色: "役割",
	角色分配: "役割の割り当て",
	解释: "説明",
	解锁: "ロックを解除する",
	"解锁 {0}": "{0}のロックを解除します",
	触发器: "トリガー",
	"触发器 ID 不能为空": "トリガー ID を空にすることはできません",
	"触发器 ID 已存在：{0}": "トリガー ID はすでに存在します: {0}",
	"触发器 {0}": "トリガー {0}",
	触发器列表: "トリガーリスト",
	"触发器已保存。": "トリガーが保存されました。",
	触发器激活: "トリガーがアクティブになりました",
	触发器类型: "トリガーの種類",
	计划: "計画中",
	计划更新失败: "スケジュールされた更新に失敗しました",
	"计划：{0} 步": "計画: {0} ステップ",
	"让 agent 完成的目标…": "エージェントに目標を完了させます...",
	记忆: "メモリ",
	记忆名称: "メモリ名",
	"记忆就是普通文件：写在这里的，助手在之后的每个会话里都能读到。": "メモリは単なる普通のファイルです。ここに書き込んだ内容は、その後のすべてのセッションでアシスタントによって読み取られます。",
	记忆档位: "メモリーギア",
	记忆续跑: "メモリ継続",
	记忆编辑: "メモリ編集",
	记忆阅读: "メモリ読み取り",
	设为预设首选: "デフォルト設定として設定",
	设备: "デバイス",
	"设备 ID": "デバイスID",
	设备与工作环境: "設備と作業環境",
	设置: "設定",
	设置分区: "パーティションの設定",
	"设置界面语言、网络连接与运行偏好。": "表示言語、ネットワーク接続、動作設定を変更します。",
	设计创作: "デザイン作成",
	询问: "確認する",
	该供应商下还没有模型: "このサプライヤーにはまだモデルがありません",
	该目录已在列表中: "ディレクトリはすでにリストにあります",
	该组还没有模型: "このグループにはまだモデルがありません",
	该连线已经存在: "接続はすでに存在します",
	详情: "詳細",
	详细调整: "詳細な調整",
	"说明何时使用，供 Agent 检索": "エージェントが取得するためにいつ使用するかを示します",
	"说明希望如何处理…": "処理方法を指定してください...",
	"请先保存工作流并解决冲突，再激活触发器": "トリガーをアクティブ化する前に、ワークフローを保存して競合を解決してください。",
	"请先新增供应商，再添加模型": "最初にサプライヤーを追加してからモデルを追加してください",
	"请先添加供应商/模型（设置 → 模型与供应商）": "最初にプロバイダーとモデルを追加してください（設定 → モデル）。",
	请先选择会话: "最初にセッションを選択してください",
	请先选择供应商: "最初にサプライヤーを選択してください",
	"请填写必填输入：{0}": "必須の入力を行ってください: {0}",
	请求中: "リクエスト中",
	"请输入有效 JSON：{0}": "有効な JSON を入力してください: {0}",
	"请选择完整归档的保存位置…": "完全なアーカイブを保存する場所を選択してください...",
	读: "読み取り",
	"读取 {0}": "{0}を読み取り中",
	读取中: "読み取り中",
	"读取中…": "読み取り中...",
	"读取了{0}个文件": "{0} ファイルが読み取られました",
	"读取了{0}个文件…": "{0} 個のファイルが読み取られました...",
	读取失败: "読み取りに失敗しました",
	读取定时任务失败: "スケジュールされたタスクの読み取りに失敗しました",
	读取文件: "ファイルを読み取り中",
	读取运行记录失败: "実行履歴の読み取りに失敗しました",
	"读取运行记录…": "実行記録を読み取り中...",
	"读取运行详情失败：{0}": "実行の詳細を読み取れませんでした: {0}",
	调度: "スケジュール設定",
	调度方式: "スケジュール方法",
	调整主界面: "メインインターフェイスを調整する",
	"调整内容区的信息密度。": "コンテンツ領域の情報密度を調整します。",
	调整子代理面板宽度: "サブエージェントパネルの幅を調整する",
	调整宽高: "幅と高さを調整する",
	调整控件: "コントロールを調整する",
	"调整此任务的执行时间、指令和运行方式。": "このタスクの実行時間、命令、および実行モードを調整します。",
	调整背景板和侧边栏: "背景パネルとサイドバーを調整する",
	调整输入栏: "入力フィールドを調整する",
	调用: "電話をかける",
	"调用 MCP 工具": "MCP ツールを呼び出す",
	"调用一次 (none)": "1 回呼び出されました (なし)",
	"调用了{0}个工具": "{0} ツールが呼び出されました",
	"调用另一个工作流。": "別のワークフローを呼び出しています。",
	"调用智能体执行任务，可按需使用工具。": "エージェントを呼び出してタスクを実行し、必要に応じてツールを使用します。",
	"象牙白与石墨灰的纯色主题。": "アイボリーホワイトとグラファイトグレーのソリッドカラーテーマ。",
	负责人: "担当者",
	"负责逐工具能力边界，不在这里重复配置。": "ツール機能の境界を定義する責任を負い、ここでは構成を繰り返しません。",
	账号: "アカウント",
	账号与设备: "アカウントとデバイス",
	"账号绑定命令将在桌面 Tauri 运行时启用。": "アカウント バインディング コマンドは、デスクトップ Tauri の実行中に有効になります。",
	资料: "リソース",
	"资料 / 记忆 / 方案 — 一个入口三块内容。": "リソース / メモリ / プラン — 3 つのセクションを 1 か所に。",
	资料库: "ライブラリ",
	"资料库 › {0}": "ライブラリ › {0}",
	"资料库 › 资料": "ライブラリ › リソース",
	资料库分区: "ライブラリのセクション",
	资料库还是空的: "ライブラリはまだ空です",
	资源: "リソース",
	超时: "タイムアウト",
	"超时 ": "タイムアウト",
	"超时 (秒)": "タイムアウト (秒)",
	"超时秒数 timeout": "タイムアウト秒タイムアウト",
	"超时（秒）": "タイムアウト (秒)",
	超高: "非常に高い",
	跟随系统: "システムに従ってください",
	"跨项目共享的记忆 — 模型在会话里读它，你在这里整理它。": "プロジェクト間で共有されるメモリ — モデルはセッションでメモリを読み取り、ここで整理します。",
	"跨项目查找会话、消息、方案与文件。": "プロジェクト全体でセッション、メッセージ、プロジェクト、およびファイルを検索します。",
	路径: "パス",
	跳过: "スキップ",
	转到注册: "登録に移動",
	转换: "変換",
	"转换（兼容）": "変換(互換)",
	轻: "低",
	输入: "入力",
	"输入你的回答…": "答えを入力してください...",
	"输入关键词搜索任务、插件或文件": "キーワードを入力してタスク、プラグイン、またはファイルを検索します",
	"输入内容...": "コンテンツを入力してください...",
	"输入内容…": "コンテンツを入力してください...",
	"输入必须是对象：{0}": "入力はオブジェクトである必要があります: {0}",
	"输入必须是数字：{0}": "入力は数値である必要があります: {0}",
	"输入必须是数组：{0}": "入力は配列である必要があります: {0}",
	输入栏: "入力フィールド",
	"输入框里的“询问 / 自动 / 完全访问”是当前会话的实时状态；切换到自动或完全访问会立即放行待审批操作。": "入力ボックスの「Ask/Auto/Full Access」は、現在のセッションのリアルタイムのステータスです。自動アクセスまたはフルアクセスに切り替えると、保留中の承認操作がすぐに解除されます。",
	输入端口: "入力ポート",
	输入端口类型: "入力ポートの種類",
	输入输出: "入力と出力",
	输出: "出力",
	"输出工作流结果。": "ワークフロー結果を出力します。",
	"输出格式（文本说明，可选）": "出力形式 (テキスト説明、オプション)",
	输出端口: "出力ポート",
	"输出端口 = JSON 字段（强制 JSON 输出）": "出力ポート = JSON フィールド (強制的に JSON 出力)",
	"输出端口 = JSON 键名（stdout 是 JSON 时自动拆分）": "出力ポート = JSON キー名 (標準出力が JSON の場合は自動的に分割されます)",
	"输出端口 = 给同名变量赋值": "出力ポート = 同じ名前の変数に値を代入します",
	输出端口类型: "出力ポートの種類",
	"输出预设的常量值。": "あらかじめ設定されている定数値を出力します。",
	过程: "プロセス",
	过程图标颜色: "プロセスアイコンの色",
	过程图标颜色十六进制值: "プロセスアイコンの色の 16 進値",
	运行: "実行",
	"运行 ID": "実行ID",
	"运行 {0}": "{0} を実行中",
	"运行一条 Shell 命令。": "シェルコマンドを実行します。",
	运行与适配: "操作と適応",
	运行中: "実行中",
	"运行中…": "実行中...",
	运行事件: "実行中のイベント",
	运行历史: "実行履歴",
	运行命令: "コマンドを実行",
	运行失败: "実行に失敗しました",
	"运行失败：{0}": "実行に失敗しました: {0}",
	运行整个工作流: "ワークフロー全体を実行する",
	运行时: "ランタイム",
	运行模式: "実行モード",
	运行模式与权限参数: "実行モードと権限パラメータ",
	"运行模式与权限：{0} · {1}": "実行モードと権限: {0} · {1}",
	运行模式选项: "実行モードのオプション",
	运行此节点: "このノードを実行しています",
	运行状态: "運転状況",
	运行策略: "ポリシーの実行",
	运行结果: "実行結果",
	"运行节点…": "ノードを実行中...",
	运行详情: "操作の詳細",
	运行输入: "入力を実行",
	"运行输入必须是 JSON 对象": "実行入力は JSON オブジェクトである必要があります",
	"运行输入（JSON，可选）": "実行入力 (JSON、オプション)",
	运行进度: "実行の進行状況",
	运行链路: "リンクを実行中",
	返回: "戻る",
	返回主会话: "メインセッションに戻る",
	返回主界面: "メイン画面に戻る",
	返回会话: "セッションに戻る",
	"返回会话（Esc）": "セッションに戻る (Esc)",
	返回列表: "リストに戻る",
	返回学习: "勉強に戻る",
	返回对话: "会話に戻る",
	返回登录: "ログインに戻る",
	还原: "復元",
	"还没有 Markdown 笔记。": "Markdown ノートはまだありません。",
	还没有供应商: "サプライヤーがまだありません",
	"还没有内容。": "まだコンテンツがありません。",
	还没有定时任务: "スケジュールされたタスクはまだありません",
	还没有工作模式: "まだ動作モードがありません",
	"还没有归档 — 在文件卡片的菜单里「归到文件夹」就会出现在这里。": "まだアーカイブされていません - ファイル カードのメニューの「フォルダーにアーカイブ」がここに表示されます。",
	"还没有摘要 — 打开写第一段。": "まだ要約がありません - 最初の段落を書くために開いています。",
	"还没有收藏的方案 — 在方案卡片的菜单里「添加到收藏」。": "お気に入りのソリューションがまだありません - ソリューション カードのメニューに [お気に入りに追加] があります。",
	还没有方案: "まだ計画はありません",
	还没有模型组: "モデル グループがまだありません",
	还没有运行历史: "実行履歴がまだありません",
	"还没有运行记录。": "実行記録がまだありません。",
	还没有项目有记忆: "まだメモリを持っているプロジェクトはありません",
	这一层还没有文件: "このレイヤーにはまだファイルがありません",
	这一行没有可打开的文件路径: "この行には開くことができるファイル パスがありません",
	"这个子代理还没有产生过程记录。": "このサブエージェントはプロセス レコードを生成していません。",
	这个文件夹还是空的: "このフォルダーはまだ空です",
	"这个文件夹还是空的 — 点右上角「新建方案」，它会建在这里。": "このフォルダーはまだ空です。右上隅の [新しいソリューション] をクリックすると、ここに作成されます。",
	"这个文件夹里还没有记忆文件。": "このフォルダーにはまだメモリ ファイルがありません。",
	这个模式可以使用全部工具: "このモードではすべてのツールを使用できます",
	"这个状态下暂无任务。": "この状態のタスクはありません。",
	"这个状态下暂无方案。": "この状態では解決策はありません。",
	"这个账号还没有已登记设备。": "このアカウントには登録されたデバイスがありません。",
	"这些信息用于连接模型服务。": "この情報は、モデル サービスに接続するために使用されます。",
	"这些设置只作为新会话的起点，不会静默改变已经运行的任务。": "これらの設定は、新しいセッションの開始点としてのみ機能し、すでに実行中のタスクを暗黙的に変更するものではありません。",
	这条消息没有可用的回合: "このメッセージに使用できるラウンドはありません",
	"这段引用在文档中出现多次，无法安全锁定；请在编辑态框选。": "この参照はドキュメント内に複数回出現するため、安全にロックできません。編集モードで選択してください。",
	这片记忆还是空的: "このメモリはまだ空です",
	"这里还没有可显示的知识点；先在学习会话中让 AI 建立知识网。": "ここに表示するナレッジ ポイントはまだありません。まず学習セッションで AI に知識ネットワークを構築させます。",
	这里还没有子文件夹: "ここにはまだサブフォルダーがありません",
	进度: "進行状況",
	进程日志: "プロセスログ",
	进行中: "進行中です",
	进阶: "高度な",
	"远程图片仅在 Study 中显示：{0}": "リモート画像は Study でのみ表示されます：{0}",
	"远端工作流有更新，请处理冲突": "リモート ワークフローが更新されました。競合を処理してください。",
	"连接一个可用的模型服务。": "利用可能なモデル サービスに接続します。",
	连接信息: "接続情報",
	连接异常: "接続例外",
	连线已更新: "接続が更新されました",
	迭代模式: "反復モード",
	"追加加载的文件（addition）": "追加ロードファイル(追加)",
	退出条件: "終了条件",
	"退出条件（Python 表达式）": "終了条件 (Python 式)",
	"退出码 ": "終了コード",
	"退出码 {0}": "終了コード {0}",
	退出账号: "アカウントからログアウトします",
	"适合长时间处理任务与配置。": "長期的な処理タスクおよび構成に適しています。",
	适应画布: "キャンバスに合わせる",
	"选中文字后右键，即可解释、询问或翻译。": "説明、質問、または翻訳するテキストを選択した後、右クリックします。",
	选填: "オプション",
	"选填，如限速、用途、注意事项等": "速度制限、目的、注意事項などのオプション。",
	"选填，留空时使用模型 ID": "オプション、空白のままの場合はモデル ID を使用します",
	选择: "選択",
	"选择 {0}": "{0}を選択してください",
	"选择一个工作目录，系统会为项目准备基础配置。": "作業ディレクトリを選択すると、システムはプロジェクトの基本構成を準備します。",
	"选择一个已登记的项目继续工作。": "作業を続行するには、登録済みプロジェクトを選択します。",
	"选择主题随系统变化、固定在一个模式，或按时段自动切换。": "システムに合わせて変更するテーマ、モードに固定するテーマ、または期間に応じて自動的に切り替えるテーマを選択します。",
	选择供应商: "サプライヤーを選択してください",
	"选择官方模板，或手动填写服务信息。": "公式テンプレートを選択するか、サービス情報を手動で入力します。",
	选择工作模式: "動作モードの選択",
	"选择工作流 JSON 文件": "ワークフロー JSON ファイルを選択してください",
	选择工作环境: "作業環境の選択",
	选择已有照片: "既存の写真を選択してください",
	选择已登记项目: "登録済み項目を選択",
	"选择应用界面的显示语言。不会更改对话内容或模型的回答语言。": "アプリの表示言語を選択します。会話内容やモデルの回答言語は変更されません。",
	选择或填写项目地址: "プロジェクトのアドレスを選択または入力します",
	"选择或输入模型 ID": "モデル ID を選択または入力してください",
	选择模型: "モデルの選択",
	选择模型组: "モデルグループの選択",
	"选择模板后，按官方页面申请 API key；免费模型通常有额度或容量限制。": "テンプレートを選択した後、公式ページから API キーを申請します。無料モデルには通常、クォータまたは容量制限があります。",
	选择此目录: "このディレクトリを選択してください",
	选择目录: "ディレクトリを選択してください",
	选择要放入: "選択して配置します",
	选择附件来源: "添付ファイルのソースを選択してください",
	选择项目: "項目を選択してください",
	"选择项目后查看成果库。": "プロジェクトを選択した後、結果ライブラリを表示します。",
	选择项目目录: "プロジェクト ディレクトリを選択してください",
	透明度: "透明性",
	"逐工具白名单、工具模式与扩展权限分别管理": "ツールのホワイトリスト、ツール モード、拡張権限を個別に管理する",
	通用: "一般",
	通用文件夹: "ユニバーサルフォルダー",
	通过对话创建笔记: "会話からメモを作成する",
	速率限制: "レート制限",
	"遍历数组 (map)": "配列 (マップ) をトラバースします",
	配图: "イラスト",
	配对新设备: "新しいデバイスのペアリング",
	配置: "構成",
	"配置 sub_agent 调用提示词，指导主 Agent 如何与何时委派子 Agent（model/mode 等）。": "sub_agent のコール プロンプト ワードを設定して、メイン エージェントにサブエージェント (モデル/モードなど) をいつどのように委任するかを指示します。",
	"配置任务的执行时间、指令和运行方式。": "タスクの実行時間、命令、および実行モードを構成します。",
	配置完成: "構成が完了しました",
	配置文件: "構成ファイル",
	配置模型供应商: "モデルプロバイダーを構成する",
	采用远端版本: "リモート バージョンを使用する",
	重做: "やり直し",
	"重做（Ctrl/Cmd+Shift+Z）": "やり直し (Ctrl/Cmd+Shift+Z)",
	重合区域: "重複領域",
	"重合区域：": "重複領域:",
	重命名: "名前を変更",
	"重命名会话 {0}": "セッション {0} の名前を変更します",
	"重命名失败：{0}": "名前の変更に失敗しました: {0}",
	重命名方案: "スキームの名前を変更します",
	重命名模型组: "モデルグループの名前を変更します",
	重新下载: "再ダウンロード",
	重新显示首次引导: "最初のブートを再表示する",
	重新检查: "再確認",
	重试: "再試行してください",
	重试中: "再試行中",
	"重试中 {0}/{1}": "{0}/{1} を再試行しています",
	重试次数: "再試行回数",
	重连中: "再接続中",
	钩子: "フック",
	钩子·已信任: "フック・信頼済み",
	链接: "リンク",
	锁定选中内容: "ロック選択",
	错误处理: "エラー処理",
	错误输出: "エラー出力",
	"长期驻留（轮次结束后继续运行）": "長期滞在(ラウンド終了後も走り続ける)",
	问题: "問題",
	间隔: "間隔",
	间隔秒数: "間隔秒",
	"间隔触发器需要 every_seconds": "間隔トリガーにはevery_秒が必要です",
	"阈值需要是 0.5 到 1024 之间的数字（GB）": "しきい値は 0.5 ~ 1024 (GB) の数値である必要があります",
	"队列 ID": "キューID",
	队列与历史: "キューと履歴",
	队列优先级: "キューの優先順位",
	"队列刷新失败：{0}": "キューの更新に失敗しました: {0}",
	队列视图: "キュービュー",
	队列运行详情: "キュー操作の詳細",
	防抖: "手ぶれ補正",
	"防抖 {0}s": "手ぶれ補正 {0}",
	防抖模式: "手ぶれ補正モード",
	附件: "添付ファイル",
	"附件上传失败：{0}": "添付ファイルのアップロードに失敗しました: {0}",
	附件预览失败: "添付ファイルのプレビューに失敗しました",
	附件预览已读取: "添付ファイルのプレビューが読み込まれました",
	降级输出: "ダウングレードされた出力",
	降级输出端口: "出力ポートをダウングレードします",
	降级默认值: "デフォルトをダウングレードします",
	"限速 {0}/{1}s": "速度制限 {0}/{1} 秒",
	随轮次结束清理: "ラウンド終了時のクリーンアップ",
	隐藏已移除: "非表示が削除されました",
	"雾蓝到奶油白的浅色渐变。": "霧の青からクリーム色の白までの光のグラデーション。",
	需压缩: "圧縮が必要です",
	需确认: "確認が必要です",
	需要你确认: "確認が必要です",
	"需要你确认，共 {0} 项": "確認が必要です、合計 {0} 個のアイテム",
	青色: "シアン",
	面板: "パネル",
	音视频: "オーディオとビデオ",
	顶对齐: "上揃え",
	项: "アイテム",
	项目: "プロジェクト",
	"项目作用域的 sub_agent 配置，会覆盖全局配置。留空保存可回退到继承的全局 / 内置默认。": "プロジェクト スコープの sub_agent 構成はグローバル構成をオーバーライドします。継承されたグローバル/組み込みのデフォルトにフォールバックするには、空白のままにします。",
	"项目作用域的元信息与 AGENTS.md 指令。": "AGENTS.md ディレクティブを使用したプロジェクト スコープのメタ情報。",
	"项目保存工作目录、会话和运行配置。你也可以打开已使用过的目录。": "プロジェクトは作業ディレクトリ、セッション、および実行構成を保存します。使用したディレクトリを開くこともできます。",
	"项目列表不可用，无法进入项目记忆": "プロジェクト リストが利用できません。プロジェクト メモリを入力できません。",
	项目名称: "プロジェクト名",
	项目图标: "プロジェクトアイコン",
	项目图标与颜色: "プロジェクトのアイコンと色",
	项目地址: "プロジェクトアドレス",
	项目外观: "プロジェクトの外観",
	"项目将保存在当前设备。": "プロジェクトは現在のデバイスに保存されます。",
	"项目尚未配置覆盖；选择策略并保存后，仅写入当前项目。": "プロジェクトはオーバーライドを使用して構成されていません。ポリシーを選択して保存すると、現在のプロジェクトのみが書き込まれます。",
	项目成果库: "プロジェクト結果ライブラリ",
	项目操作: "プロジェクトの操作",
	"项目文件和自动生成的 AGENTS.md 将存放在此目录。": "プロジェクト ファイルと自動生成された AGENTS.md はこのディレクトリに保存されます。",
	项目目录: "プロジェクトディレクトリ",
	项目规则: "プロジェクトルール",
	项目记忆: "プロジェクトメモリ",
	"项目记忆按项目归档 — 先选一个项目，再整理它的记忆。": "プロジェクトの思い出はプロジェクトごとにアーカイブされます。まずプロジェクトを選択してから、その思い出を整理します。",
	项目设置: "プロジェクト設定",
	项目设置分区: "プロジェクト設定パーティション",
	"项目里进出的文件 — 用户上传、中间产物与最终产物。": "プロジェクト内外のファイル - ユーザーのアップロード、中間製品、および最終製品。",
	项目颜色: "アイテムの色",
	"项；文件本身不会被删除。": "アイテム;ファイル自体は削除されません。",
	预览: "プレビュー",
	"预览 {0}": "{0} をプレビュー",
	预览排版: "レイアウトのプレビュー",
	预设颜色: "デフォルトの色",
	预设首选: "デフォルトの設定",
	频率: "周波数",
	颜色: "色",
	"颜色节点、透明度与界面密度": "カラーノード、透明度、インターフェース密度",
	风险扫描: "リスクスキャン",
	首个执行: "最初の実行",
	首次任务: "最初のミッション",
	首次使用引导: "初回起動",
	验证: "検証",
	验证未通过: "認証に失敗しました",
	高: "高",
	"高危命令默认需要运行前确认（自动批准模式除外）。": "高リスクのコマンドは、デフォルトで実行前に確認が必要です (自動承認モードを除く)。",
	高级工具白名单: "高度なツールのホワイトリスト",
	高级设置: "詳細設定",
	高级调整: "高度な調整",
	"高级适配 JSON": "高度な適応 JSON",
	"高级适配 JSON 必须是对象": "Advanced Adaptation JSON はオブジェクトである必要があります",
	默认: "デフォルト",
	"默认值（空=哨兵跳过）": "デフォルト値 (空 = センチネルはスキップ)",
	"默认内核 provider": "デフォルトのカーネルプロバイダー",
	默认多模态解析模型: "デフォルトのマルチモーダル解析モデル",
	"默认审批策略保存失败，已回滚：{0}": "デフォルトの承認ポリシーは保存に失敗し、ロールバックされました: {0}",
	默认搜索内核: "デフォルトの検索カーネル",
	默认模型: "デフォルトのモデル",
	"（国内可达，推荐）· bing（英文/分词正常词可用）· ddg（海外备胎）。 外部工具（GPL/AGPL 等独立进程）经 subprocess/http 接入，需手动配置 JSONC。": "(国内で到達可能、推奨) · bing (英語/普通分詞が利用可能) · ddg (海外のスペアタイヤ)。外部ツール (GPL/AGPL などの独立したプロセス) は subprocess/http 経由でアクセスされ、JSONC を手動で構成する必要があります。",
	"（支持": "(サポートされています",
	"（无）": "(なし)",
	"（日志为空）": "(ログが空です)",
	"（暂无日志输出）": "(まだログ出力はありません)",
	"（检查网络后重试）": "(ネットワークを確認して再試行してください)",
	"（空指令）": "(空のコマンド)",
	"（统一配置目录）。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。": "(統合構成ディレクトリ)。 「プロジェクト設定 → プロジェクト」でプロジェクト レベルのルールを編集してください。この 2 つはシステム プロンプト ワードを挿入するために一緒に追加されます。",
	"（还没有内容）": "(まだコンテンツがありません)",
	"（还没有摘要）": "(概要はまだありません)",
	"（默认 work_root）": "(デフォルトの work_root)",
	"（默认模型）": "(デフォルトモデル)",
	"＋ 新增模型": "+ 新しいモデルを追加",
	"＋ 新建供应商": "+ 新しいサプライヤーを作成",
	"＋ 追加文件": "+ ファイルを追加",
	"，且无法恢复。": "、復元できません。",
	"，但没有适用于本平台的安装包（可到发布页查看）": "ですが、このプラットフォームに適したインストール パッケージがありません (リリース ページで確認できます)",
	"，全局叠加到每个工作区（工作区自己的 load_context.jsonc 在其上叠加）。CLI：": "、各ワークスペースにグローバルにオーバーレイします (ワークスペース独自のload_context.jsonc がその上にオーバーレイされます)。 CLI:",
	"，移动端为应用私有技能目录）。": "、モバイル端末はアプリケーションのプライベート スキル ディレクトリです)。",
	"，里面的条目也会一起删掉": "、内部のエントリも一緒に削除されます。",
	"：暂无可配置参数": ": 設定パラメータがまだありません",
	"thinking.off": "オフ",
	"保存修改？": "変更を保存しますか？",
	丢弃修改: "変更を破棄",
	"未能保存，请检查修改后重试。": "保存できませんでした。変更内容を確認して再試行してください。",
	自动恢复阈值: "自動再開のしきい値",
	子代理指南: "サブエージェントガイド",
	代理地址: "プロキシアドレス",
	直连地址: "直接接続先",
	"CA 证书": "CA 証明書",
	"请填写必填项并检查输入格式。": "必須項目と入力形式を確認してください。",
	"配置已保存，但未能完成同步：{0}": "設定は保存されましたが、同期を完了できませんでした：{0}",
	继续运行: "実行を再開",
	重试启动: "起動を再試行",
	"新插件系统（预览）": "新しいプラグインシステム（プレビュー）",
	"与当前插件页互不影响。这里只验证清单、启停和卸载。": "現在のプラグインページとは独立しています。ここではマニフェスト、有効化、アンインストールのみを確認します。",
	"还没有插件。在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。": "プラグインはまだありません。name と version だけを書いた plugin.json をプラグインルートに置くと表示されます。",
	禁用: "無効化",
	没有声明能力: "宣言された機能はありません",
	"声明错误：{0}": "宣言エラー：{0}",
	"加载错误 {0}": "読み込みエラー {0}",
	"卸载 {0}？data 目录会保留。": "{0} をアンインストールしますか？data ディレクトリは保持されます。",
	"已卸载 {0}，data 目录保留。": "{0} をアンインストールしました。data ディレクトリは保持されています。",
	会修改数据: "データを変更します",
	"sha256（可选）": "sha256（任意）",
	"{0} 条匹配": "{0} 件が一致",
	"内核（不可替换）": "カーネル（置き換え不可）",
	"加载配置中…": "設定を読み込み中…",
	压缩包: "ZIP アーカイブ",
	可替换模块: "置き換え可能モジュール",
	"字段 {0} 需要合法的 JSON。": "フィールド {0} は有効な JSON である必要があります。",
	"已保存 {0} 的配置。": "{0} の設定を保存しました。",
	"当前环境没有桌面窗口，插件窗口只能在桌面端打开。": "この環境にはデスクトップウィンドウがないため、プラグインウィンドウはデスクトップ版でのみ開けます。",
	"打开窗口 {0}": "ウィンドウ {0} を開く",
	收起配置: "設定を閉じる",
	"更新（同名替换，data 保留）": "更新（同名置き換え、data は保持）",
	"查行为表：模块名或片段（如 prompt、plugin_system.host）": "ビヘイビア表を検索：モジュール名や断片（例 prompt、plugin_system.host）",
	查询: "検索",
	没有声明依赖: "依存関係の宣言なし",
	"清单、启停、安装、更新与卸载都在这里。": "マニフェスト・有効/無効・インストール・更新・アンインストールはすべてここで行います。",
	"确定执行 {0}？": "{0} を実行しますか？",
	"确定执行 {0}？该操作会修改数据。": "{0} を実行しますか？この操作はデータを変更します。",
	"自定义配置面板加载失败：{0}": "カスタム設定パネルの読み込みに失敗しました：{0}",
	"这个插件没有可配置项。": "このプラグインに設定項目はありません。",
	筛选文档: "ドキュメントを絞り込む",
	"Wiki 目录": "Wiki 目次",
	目录: "目次",
	文档导航: "ドキュメントナビ",
	没有匹配的文档: "一致するドキュメントがありません",
	没有可用的文档: "利用できるドキュメントがありません",
	"data 目录会保留": "data ディレクトリは保持されます",
	"{0} / {1}": "{0} / {1}",
	"{0} 个已启用": "{0} 個が有効",
	"{0} 个插件": "プラグイン {0} 個",
	"{0} 个需要处理": "{0} 個の対応が必要",
	"依赖：{0}": "依存関係：{0}",
	入口: "入口",
	全局: "グローバル",
	"分屏打开 {0}": "{0} を分割画面で開く",
	"卸载 {0}": "{0} をアンインストール",
	"卸载插件？": "プラグインをアンインストールしますか？",
	启动失败: "起動に失敗",
	"启用 {0}": "{0} を有効にする",
	"在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。": "プラグインのルートに name と version だけを書いた plugin.json を置くと表示されます。",
	声明错误: "宣言エラー",
	复制安装路径: "インストールパスをコピー",
	安全模式已跳过: "セーフモードでスキップ",
	安装或更新插件: "プラグインのインストールまたは更新",
	安装来源: "インストール元",
	安装来源地址: "インストール元のアドレス",
	已停止: "停止済み",
	"已安装 {0}": "{0} をインストールしました",
	"已更新 {0}": "{0} を更新しました",
	"换个关键词，或清除筛选条件。": "別のキーワードを試すか、フィルターを解除してください。",
	"插件代码已更新，重启应用后模块覆盖和全局脚本将生效。": "プラグインコードが更新されました。アプリを再起動するとモジュールの上書きとグローバルスクリプトが有効になります。",
	插件配置: "プラグイン設定",
	"搜索插件、能力或路径": "プラグイン、機能、パスを検索",
	收起安装: "インストールを閉じる",
	"更新会覆盖同名插件，data 目录会保留。": "更新は同名のプラグインを上書きします。data ディレクトリは保持されます。",
	未声明能力: "機能は未宣言",
	"本地目录、压缩包或链接，三种来源共用一条流程。": "ローカルフォルダ、アーカイブ、リンクの 3 つのソースは同じ流れで扱います。",
	查询行为表: "動作テーブルを検索",
	"模块名或片段（如 prompt、plugin_system.host）": "モジュール名または断片（例：prompt、plugin_system.host）",
	正在切换: "切り替え中",
	正在启动: "起動中",
	"没有加载错误。": "読み込みエラーはありません。",
	没有匹配的插件: "一致するプラグインがありません",
	没有描述: "説明なし",
	清除筛选: "フィルターを解除",
	"禁用 {0}": "{0} を無効にする",
	等待启动: "起動待ち",
	筛选插件: "プラグインを絞り込む",
	缺失: "不足",
	行为表查询与加载错误: "動作テーブルの検索と読み込みエラー",
	诊断与行为表: "診断と動作テーブル",
	运行就绪: "実行準備完了",
	还没有插件: "プラグインはまだありません",
	需要处理: "対応が必要",
	"（缺 {0}，可用 pip 安装；不阻止安装）": "（{0} が不足。pip でインストール可能。インストールは継続）",
	自定义配置面板加载失败: "カスタム設定パネルの読み込みに失敗",
	无法加载插件: "プラグインを読み込めません",
	"检查后台连接后再试一次。": "バックエンドの接続を確認して、もう一度お試しください。",
	再试一次: "再試行",
	"QQ robot": "QQ robot",
	插件页面: "Plugins view",
	源代码与许可证: "Source and licenses",
	"当前显示缓存目录；安装时会重新核对 GitHub 最新发布。": "Showing the cached catalog. Installation checks the latest GitHub release again.",
	插件市场: "Plugin market",
	"从 GitHub 安装插件": "Install plugins from GitHub",
	插件能力: "Capabilities",
	"暂时无法获取市场目录，请检查网络后重试。": "The catalog is unavailable. Check your connection and retry.",
	"正在连接插件市场…": "Connecting to the plugin market…",
	版本暂不可用: "Version unavailable",
	"独立发布，按需安装。网络拓展可用时自动优化下载，安装前校验文件。": "Independently released, installed on demand. Network Exploration optimizes downloads when available; packages are verified before installation.",
	视频与字幕检索: "Video and transcript search",
	内容与信息: "Content and information",
	重新连接: "Reconnect",
	每日内容简报: "Daily content digests",
	消息与协作: "Messaging",
	刷B站: "Bilibili",
	"QQ 私聊与群聊": "QQ chats and groups",
	已安装: "Installed",
	"下载并校验中…": "Downloading and verifying…",
	持久会话: "Persistent sessions",
	消息提醒: "Message reminders",
	暂不可用: "Unavailable",
	changed: "changed",
	有新版本: "Update available",
	审批与文件投递: "Approvals and file delivery",
	"插件已安装，可在“已安装”中配置和管理。": "Plugin installed. Configure and manage it under Installed.",
	"把 Sunday 接入 QQ 私聊与群聊，保留会话、审批续跑与文件投递。": "Connect Sunday to QQ chats and groups with persistent sessions, approval continuation, and file delivery.",
	"读取视频字幕、整理值得看的内容，生成日报并发送提醒。": "Read video transcripts, curate content, generate daily digests, and send reminders.",
	"Assistant 显示": "Assistant 表示",
	"只影响界面显示：是否用气泡、是否自动拆分，以及显示的名称与头像；对话记录、上下文和消息协议都不变。": "表示だけに影響します。吹き出しの有無、自動分割、表示名とアバターを変更できますが、会話履歴・コンテキスト・メッセージプロトコルは変わりません。",
	"Assistant 可选择是否使用消息气泡，开启后回复以气泡呈现，关闭时保持无边框正文。": "Assistant の返信に吹き出しを使うか選べます。オンにすると吹き出しで表示し、オフのときは枠なしの本文のままです。",
	使用消息气泡: "吹き出しを使う",
	"自动气泡拆分会把一条长回复按段落与标题拆成多个气泡；代码块、公式和表格保持完整，关闭后整条回复只显示为一个气泡。": "自動分割は長い返信を段落と見出しで複数の吹き出しに分けます。コードブロック・数式・表は分割しません。オフにすると返信全体が一つの吹き出しになります。",
	自动气泡拆分: "自動吹き出し分割",
	"显示名称：留空时使用默认名称（Assistant）。": "表示名：空欄の場合は既定名（Assistant）を使います。",
	"例如 Sunday": "例：Sunday",
	"头像：上传一张图片并调整裁切；留空时显示名称首字母。": "アバター：画像をアップロードして切り抜きを調整します。空欄の場合は名前の頭文字を表示します。",
	头像: "アバター",
	"例如 https://example.com/avatar.png": "例：https://example.com/avatar.png",
	图层: "レイヤー",
	元素: "要素",
	未分层: "未設定",
	"在「{0}」内": "「{0}」内",
	父层自动: "親レイヤーは自動",
	"父层 z={0}": "親レイヤー z={0}",
	"自动层（按文档顺序，后绘制的在上）": "親レイヤー内の自動サブレイヤー（文書順、後に描画されたものが上）",
	关闭编辑器: "エディタを閉じる",
	收起面板: "パネルを閉じる",
	展开面板: "パネルを開く",
	编辑模式: "編集モード",
	"编辑模式已关闭，界面可正常操作。": "編集モードはオフです。画面は通常どおり操作できます。",
	不保存修改并退出: "保存せずに終了",
	"在界面上点选组件，或从下面选择。": "画面の部品をクリックするか、下から選びます。",
	"正在预览真实界面，修改会立即生效。": "実際の画面をプレビュー中です。変更はすぐ反映されます。",
	属性: "プロパティ",
	"先选择一个组件。": "先に部品を選択してください。",
	"这个组件是业务入口，只能调整外观，不能移动或隐藏。": "この部品は業務の入口です。外観のみ変更でき、移動や非表示はできません。",
	文字颜色: "文字色",
	背景颜色: "背景色",
	"自动（跟随页面）": "自動（ページに従う）",
	锚点: "アンカー",
	横向: "横方向",
	纵向: "縦方向",
	不锚定: "アンカーなし",
	横向锚点: "横方向アンカー",
	纵向锚点: "縦方向アンカー",
	横向距离: "横方向の距離",
	纵向距离: "縦方向の距離",
	"锚点=到父容器某条边的距离，不会小于 0。": "アンカーは親コンテナの辺までの距離で、0 未満にはなりません。",
	自定义颜色: "カスタム色",
	透明: "透明",
	主区域底色: "メイン面の色",
	主区域柔和底色: "メイン面の淡い色",
	应用底色: "アプリ背景色",
	输入区底色: "入力欄の色",
	控件底色: "コントロールの色",
	背景颜色令牌无效: "背景色トークンが無効です",
	圆角: "角丸",
	间距: "間隔",
	字号: "文字サイズ",
	层级: "重なり順",
	"显示/隐藏图层": "レイヤーの表示/非表示",
	"锁定/解锁图层": "レイヤーのロック/解除",
	"第 {0} 层": "{0} 層目",
	显示: "表示",
	清除这个组件的修改: "この部品の変更を消去",
	有未发布修改: "未公開の変更あり",
	已同步: "同期済み",
	发布: "公開",
	受保护: "保護",
	仅外观: "外観のみ",
	可编辑: "編集可",
	"文件不是有效的主题 JSON": "テーマ JSON として無効なファイルです。",
	编辑布局: "レイアウトを編集",
	打开编辑器: "エディタを開く",
	"进入可视化编辑器，调整组件的颜色、背景、圆角、字号与层级；修改会立即预览，发布后保存。": "ビジュアルエディタで色・背景・角丸・文字サイズ・重なり順を調整します。変更はすぐプレビューされ、公開時に保存されます。",
	基础样式: "基本スタイル",
	窄于: "次の幅未満",
	按当前宽度加断点: "現在の幅でブレークポイントを追加",
	删除这个断点: "このブレークポイントを削除",
	"正在编辑窄屏覆盖，只影响该宽度以下。": "狭い幅の上書きを編集中です。この幅以下のみに適用されます。",
	"正在编辑这一条，只影响它自己。": "この 1 件のみを編集しています。ほかには影響しません。",
	横向位置: "横位置",
	纵向位置: "縦位置",
	背景素材: "背景画像",
	选择图片: "画像を選ぶ",
	更换图片: "画像を差し替える",
	图片位置: "画像の位置",
	图片缩放: "画像の拡大率",
	拖动九宫格选择图片显示的部分: "グリッドをドラッグして表示部分を選びます",
	"九宫格就是实际显示的部分，拖动可直接改取景。": "グリッドが実際の表示範囲です。ドラッグで構図を変更できます。",
	模板样式: "スタイルテンプレート",
	允许溢出组件: "部品外への表示を許可",
	"图片过大，单张不能超过 1.5MB": "画像が大きすぎます。1 枚 1.5MB 以下にしてください",
	图片读取失败: "画像の読み込みに失敗しました",
	对齐与分布: "整列と分布",
	右对齐: "右揃え",
	垂直居中: "垂直中央",
	底对齐: "下揃え",
	水平分布: "水平分布",
	垂直分布: "垂直分布",
	top: "上",
	right: "右",
	bottom: "下",
	left: "左",
	上: "上",
	右: "右",
	下: "下",
	左: "左",
	颜色样式: "カラースタイル",
	纯色: "単色",
	渐变: "グラデーション",
	玻璃: "ガラス",
	高透: "高透過",
	低透: "低透過",
	高透玻璃: "高透過ガラス",
	低透玻璃: "低透過ガラス",
	玻璃样式: "ガラススタイル",
	"整个区域换成现成玻璃材质，不再单独调色。": "領域全体を既存のガラス素材に置き換えます。個別の色調整はありません。",
	适应方式: "表示方法",
	铺满: "全体を覆う",
	完整显示: "全体を表示",
	平铺: "タイル",
	拉伸: "引き伸ばし",
	"支持 PNG、JPEG、GIF、WebP、AVIF、SVG；动图会照常播放。": "PNG、JPEG、GIF、WebP、AVIF、SVG に対応。アニメーション画像もそのまま再生されます。",
	实验性功能: "実験的機能",
	实验性: "実験的",
	"分屏文件预览（实验性）": "分割ファイルプレビュー（実験的）",
	"图片、音视频、PDF、Office 与 Markdown 文件会在内置分屏里直接打开。功能仍在完善，遇到显示异常可以关闭，改回默认应用打开。": "画像・音声・動画・PDF・Office・Markdown ファイルを内蔵の分割ペインで直接開きます。まだ調整中のため、表示に問題がある場合はオフにして既定のアプリで開いてください。",
	玻璃材质: "ガラス素材",
	"开启后整个区域变成玻璃表面，上面的颜色、渐变或图片就是它的着色。": "オンにすると領域全体がガラス表面になり、上の色・グラデーション・画像がその着色になります。",
	底色: "下地の色",
	上传图片: "画像をアップロード",
	缩放: "ズーム",
	请选择图片文件: "画像ファイルを選択してください",
	"图片不能超过 12 MB": "画像は 12 MB 以下にしてください",
	"图片读取失败，请换一张再试": "画像を読み込めませんでした。別の画像をお試しください",
	"这张图片打不开，请换一张再试": "この画像を開けませんでした。別の画像をお試しください",
	"无法处理这张图片，请换一张再试": "この画像を処理できませんでした。別の画像をお試しください",
	拖动图片调整裁切位置: "画像をドラッグして切り抜き位置を調整",
	"拖动图片调整位置，用滑块缩放；圆圈内就是头像实际显示的部分。": "画像をドラッグして位置を調整し、スライダーでズームします。円の内側がアバターとして実際に表示される部分です。",
	头像大小: "アバターサイズ",
	圆角率: "角丸率",
	分组名称: "グループ名",
	"删除分组 {0}": "グループ「{0}」を削除",
	"删除分组？": "グループを削除しますか？",
	所属分组: "所属グループ",
	按分组筛选: "グループで絞り込み",
	新建分组: "グループを作成",
	核心: "コア",
	移动到分组: "グループへ移動",
	管理分组: "グループを管理",
	"还没有分组。新建一个，把技能归类到瀑布流的各个分区。": "グループはまだありません。作成してスキルを分類しましょう。",
	"这个分组还没有技能。在卡片下方的分组菜单里把技能移进来。": "このグループにはスキルがありません。カード下のメニューから移動できます。",
	重命名分组: "グループ名を変更",
	按事件筛选: "イベントで絞り込み",
	"这个事件下没有 Hook。切回「全部」看看其他事件。": "このイベントには Hook がありません。「すべて」に切り替えて確認してください。",
	"会话「{0}」已完成，点击打开": "セッション「{0}」が完了しました。クリックで開く",
	"会话「{0}」执行失败，点击打开": "セッション「{0}」が失敗しました。クリックで開く",
	打开会话: "セッションを開く",
	桌宠: "デスクトップペット",
	"展开其余 {0} 项": "残り {0} 件を表示",
	部分文件不存在: "一部のファイルが見つかりません",
	"调用 {0} 次": "{0} 回呼び出し",
	尚未调用: "まだ使われていません",
	"总调用 {0} 次": "合計 {0} 回呼び出し",
	关闭分屏: "ペインを閉じる",
	关闭最小屏: "最小のペインを閉じる",
	"内置浏览器还没就绪（宿主尚未注册浏览器入口）": "内蔵ブラウザの準備ができていません（ホストが入口を登録していません）",
	内置浏览器需要在桌面应用里使用: "内蔵ブラウザはデスクトップアプリでのみ使えます",
	"分屏 · {0} 个，已折叠（窗口太小）": "分割 · {0} 個、折りたたみ中（ウィンドウが小さい）",
	"分屏已折叠 · {0} 块": "分割は折りたたみ中 · {0} 個",
	"可拖可缩的小窗，不动当前布局": "ドラッグ・リサイズできる小窓。今のレイアウトはそのまま",
	"呈现形式：{0}": "表示形式：{0}",
	在当前页打开链接: "現在のページでリンクを開く",
	"当前窗口放不下分屏：可先开启紧凑分屏，或把窗口调宽后重试": "このウィンドウでは分割ペインを置けません。コンパクト分割を有効にするか、ウィンドウを広げて再試行してください",
	打开浏览器: "ブラウザを開く",
	"把标签拖到这里，或者直接打开内容": "ここにタブをドロップするか、コンテンツを開いてください",
	把网页提回前面: "ページを前面へ戻す",
	把网页置底: "ページを背面へ（枠は残す）",
	"拖动中段调整 · 吸附 25/50/75（Alt 关闭）· 双击均分 · 右键更多操作 · Esc 撤回": "中央をドラッグして調整 · 25/50/75 にスナップ（Alt で解除） · ダブルクリックで均等 · 右クリックで詳細 · Esc で取り消し",
	放回分屏: "分割表示に戻す",
	"无法读取剪贴板，请先复制一个链接": "クリップボードを読み取れません。リンクをコピーしてください",
	暂不提示: "後で通知",
	松手放下: "離して配置",
	"正在聚焦 {0}": "{0} にフォーカス中",
	"没有找到 http(s) 链接": "http(s) リンクが見つかりません",
	浏览器: "ブラウザ",
	"窗口太小，分屏已折叠": "ウィンドウが小さいため、分割表示は折りたたまれています",
	"窗口太小，分屏已折叠 · 点一下启用紧凑分屏": "ウィンドウが小さいため、分割表示は折りたたまれています · クリックでコンパクト分割を有効化",
	"窗口放不下，分屏已收成折叠条": "ウィンドウが足りないため、分割はストリップに折りたたまれました",
	紧凑分屏: "コンパクト分割",
	"紧凑分屏 {0}px": "コンパクト分割 {0}px",
	"聚焦 {0}": "{0} にフォーカス",
	这块分屏还空着: "このペインはまだ空です",
	"这块屏已经到最小宽度，再拖也放不下": "このペインは最小幅に達しています",
	退出紧凑分屏: "コンパクト分割を終了",
	"退出聚焦 (Esc)": "フォーカスを解除 (Esc)",
	"需要 {0}px，当前 {1}px": "必要 {0}px、現在 {1}px",
	页面缩放: "ページのズーム",
	"页面缩放 · 点击还原 100%": "ページのズーム · クリックで 100% に戻す",
	打开内容: "コンテンツを開く",
	"打开内容…": "コンテンツを開く…",
	辅助对话: "補助チャット",
	文本编辑器: "テキストエディタ",
	未命名: "名称未設定",
	文件预览: "ファイルプレビュー",
	文件树: "ファイルツリー",
	向右分屏: "右に分割",
	向下分屏: "下に分割",
	两列: "2列",
	两行: "2行",
	左主右双: "左メイン＋右2列",
	四格: "4分割",
	退出聚焦: "フォーカス解除",
	聚焦当前屏: "このペインにフォーカス",
	恢复分屏: "分割を戻す",
	收起分屏: "分割を畳む",
	关闭当前屏: "このペインを閉じる",
	标签操作: "タブ操作",
	移到右侧新分屏: "右の新しい分割へ移動",
	移到下方新分屏: "下の新しい分割へ移動",
	"移到分屏 {0}": "分割 {0} へ移動",
	关闭标签: "タブを閉じる",
	合并这两块分屏: "この2つの分割を統合",
	交换这两块分屏: "この2つの分割を入れ替え",
	分屏边界: "分割の境界",
	"分屏 {0}": "分割 {0}",
	拖动角新建分屏: "角をドラッグして分割を作成",
	调整分屏大小: "分割サイズを調整",
	分屏标签: "分割タブ",
	"关闭 {0}": "{0} を閉じる",
	查看其他屏: "他のペインを見る",
	悬浮浏览器: "フローティングブラウザ",
	以悬浮窗打开: "フローティングウィンドウで開く",
	收回分屏: "分割表示へ戻す",
	"只有网页可以在分屏 / 全屏 / 悬浮之间切换": "分割・全画面・フローティングを切り替えられるのはウェブページだけです",
	"先打开一个网页，再切换呈现形式": "先にウェブページを開いてから表示形式を切り替えてください",
	"先在分屏里打开一个网页，再切换呈现形式": "先に分割表示でウェブページを開いてから表示形式を切り替えてください",
	关闭这个悬浮窗: "このフローティングウィンドウを閉じる",
	呈现形式: "表示形式",
	"呈现形式：{0} · 点击切换": "表示形式：{0} · クリックで切り替え",
	"呈现形式：{0} · Ctrl+Shift+M 循环": "表示形式：{0} · Ctrl+Shift+M で循環",
	文件互传: "ファイル転送",
	收到的文件: "受信したファイル",
	打开所在文件夹: "フォルダーを開く",
	未命名文件: "名称未設定のファイル",
	等待对方接受: "相手の承認待ち",
	传输中: "転送中",
	直连: "直接接続",
	经中继: "リレー経由",
	正在判定: "判定中",
	接收: "受信",
	新: "新着",
	"来自 {0}": "{0} から",
	"对方不在可信设备名单里，可能已被撤销授权。重新配对后再发送。": "相手は信頼済みデバイス一覧にありません。認可が取り消された可能性があります。再ペアリングしてから送信してください。",
	"文件名不合法（空名、包含 .. 或系统保留名），换一个名字再发。": "ファイル名が不正です（空、.. を含む、または予約名）。名前を変えて再度送信してください。",
	"传输参数不符合约定（块序号或块大小不对），这一次已被丢弃。": "転送パラメータが約定に合いません（チャンク番号またはサイズが不正）。この試行は破棄されました。",
	"文件超过单文件 8 GiB 上限，请先分割再发。": "ファイルが 1 ファイル 8 GiB の上限を超えています。分割してから送信してください。",
	"这次传输已经不在进行中（可能已过期或已被取消）。": "この転送は進行中ではありません（期限切れまたはキャンセル済み）。",
	"同时在传的文件太多，等这一批传完再发。": "同時転送中のファイルが多すぎます。このバッチが終わってから送信してください。",
	"写盘失败：对方磁盘已满，或接收目录不可写。": "書き込みに失敗しました。相手のディスクが満杯か、受信フォルダに書き込めません。",
	"收发字节数与约定不一致，文件不完整，已丢弃。": "送受信バイト数が約定と一致しません。ファイルは不完全なため破棄しました。",
	"长时间没有新数据，传输已中断。": "長時間新しいデータがないため、転送を中断しました。",
	"传输已取消。": "転送はキャンセルされました。",
	"对方拒绝了这次传输。": "相手がこの転送を拒否しました。",
	"传输出错，稍后可以重试。": "転送でエラーが発生しました。後で再試行できます。",
	"这条记录没有落盘路径。": "この記録には保存先のパスがありません。",
	"还没有传输记录。在文件上点「发送到设备」就能开始。": "転送履歴はまだありません。ファイルの「デバイスへ送信」から開始できます。",
	"还没收到过文件。对端发过来的文件会出现在这里。": "まだファイルを受け取っていません。相手から送られたファイルがここに表示されます。",
	"这次发送不是本窗口发起的，重新从文件那里再发一次。": "この送信はこのウィンドウからのものではありません。ファイルから再度送信してください。",
	"未配对 · 先在这台设备上扫码配对": "未ペアリング · まずそのデバイスでコードをスキャンしてください",
	"离线 · 打开对方设备上的远程连接后再发": "オフライン · 相手のデバイスでリモート接続を有効にしてから送信してください",
	"在线 · {0}": "オンライン · {0}",
	"没有选中文件。": "ファイルが選択されていません。",
	"只支持发送本机文件，这个路径在本机打不开。": "送信できるのはこの端末のファイルだけです。このパスはこの端末では開けません。",
	"文件超过单文件 8 GiB 上限，请先分割。": "ファイルが 1 ファイル 8 GiB の上限を超えています。分割してください。",
	"还没有可选设备。": "選択できるデバイスがありません。",
	"这台设备还没配对，不能接收文件。": "このデバイスは未ペアリングのため、ファイルを受信できません。",
	"这台设备当前离线，等它连上再发。": "このデバイスはオフラインです。接続してから送信してください。",
	"文件较大，传输期间保持两台设备都在线。": "大きなファイルです。転送中は両方のデバイスをオンラインにしてください。",
	"这次走中继，速度会慢一些。": "この転送はリレー経由のため、速度が落ちます。",
	发送到设备: "デバイスへ送信",
	选择一台设备: "デバイスを選択",
	无法发送: "送信できません",
	"这台电脑上还没有配对的设备。先在「设备连接」里配对。": "このコンピューターにはまだペアリング済みのデバイスがありません。先に「デバイス接続」でペアリングしてください。",
	"发送没有开始：{0}": "送信が開始されませんでした: {0}",
	"发送没有开始。": "送信が開始されませんでした。",
	"正在读取设备…": "デバイスを読み込み中…",
	"发送需要在桌面应用里使用。": "送信はデスクトップアプリで利用できます。",
	"这台设备没有地址票，先在「设备连接」里重新扫码配对。": "このデバイスのアドレスチケットがありません。先に「デバイス接続」で QR コードを読み直してください。",
	"发送中：{0}": "送信中: {0}",
	"这个语言暂时不支持翻译：{0}": "この言語はまだ翻訳に対応していません：{0}",
	"目标语言不能选「自动检测」。": "翻訳先に「自動検出」は選べません。",
	"原文和目标语言相同，不需要翻译。": "原文と翻訳先の言語が同じなので、翻訳は不要です。",
	"这块区域里没有可翻译的文字。": "この範囲には翻訳できる文字がありません。",
	"这台机器上还没有可用的文本模型。先在「设置 → 模型」里加一个，再回来翻译。": "この PC にはまだ使えるテキストモデルがありません。「設定 → モデル」で追加してから翻訳してください。",
	"读不到模型目录：{0}": "モデル一覧を読み込めません：{0}",
	后端没有返回这次调用的编号: "バックエンドが今回の呼び出し ID を返しませんでした",
	"模型没有返回译文，可以换一个模型再试。": "モデルが訳文を返しませんでした。別のモデルで試してください。",
	"这次翻译失败了，可以换一个模型再试。": "翻訳に失敗しました。別のモデルで試してください。",
	"翻译等待超时（{0} 秒）：模型一直没返回结果。": "翻訳がタイムアウトしました（{0} 秒）。モデルから結果が返りません。",
	"翻译需要在桌面应用里运行。": "翻訳はデスクトップアプリで実行してください。",
	原文语言: "原文の言語",
	目标语言: "翻訳先の言語",
	"正在翻译…": "翻訳中…",
	"用 {0} 翻译 · 译文属于不可信内容": "{0} で翻訳 · 訳文は信頼できない内容です",
	译文属于不可信内容: "訳文は信頼できない内容です",
	填入说明: "説明欄に入れる",
	"复制没成功：点一下下面这段译文全选，按 Ctrl+C 复制": "コピーできませんでした。下の訳文をクリックして全選択し、Ctrl+C でコピーしてください。",
	"模型返回的行数和原文对不上，逐行对照暂时不可用。": "モデルが返した行数が原文と一致しないため、行ごとの対応表示は利用できません。",
	自动检测: "自動検出",
	简体中文: "簡体字中国語",
	繁體中文: "繁体字中国語",
	English: "英語",
	日本語: "日本語",
	한국어: "韓国語",
	"已开始发送：{0}": "送信を開始しました：{0}",
	切换工作区布局: "ワークスペースのレイアウトを切り替え",
	切换到别的子代理: "別のサブエージェントに切り替え",
	还没有其他子代理: "まだ他のサブエージェントはいません",
	切换主内容: "メイン内容を切り替え",
	内容类型: "コンテンツ種別",
	打开方式: "開き方",
	设为主区: "メイン領域に設定",
	打开为浮层: "オーバーレイで開く",
	固定到工作区: "ワークスペースに固定",
	已打开的内容: "開いているコンテンツ",
	主内容: "メイン内容",
	固定: "固定",
	"固定到这里？": "ここに固定しますか？",
	"解除固定（恢复浮层）": "固定を解除（フローティングに戻す）",
	"固定为分屏区域…": "分割領域に固定…",
	"Agent 对话": "Agent との会話",
	在主区打开浏览器: "メイン領域でブラウザーを開く",
	在主区打开资料库: "メイン領域でライブラリを開く",
	早上好: "おはようございます",
	下午好: "こんにちは",
	晚上好: "こんばんは",
	"输入网址开始，或者把想查的东西写在这里": "URL を入力するか、調べたいことをここに書いてください",
	搜索或输入网址: "検索または URL を入力",
	隐藏问候语: "あいさつを隠す",
	网页: "ウェブ",
	回到输入栏: "入力欄に戻る",
	打开分屏文件树: "分割ファイルツリーを開く",
	打开资料库页面: "ライブラリページを開く",
	"上一个网页还在打开，稍等一下再试": "前のページをまだ開いています。少し待ってからもう一度お試しください",
	"这块分屏还没有空间显示网页：把窗口拉宽或把分屏拉大，网页就会在这里打开": "この分割ペインにはまだページを表示する余白がありません。ウィンドウを広げるか分割を大きくすると、ここでページが開きます",
	"打开网页超时（15 秒没有回应）": "ページを開くのがタイムアウトしました（15 秒応答なし）",
	置顶此窗口: "このウィンドウを最前面へ",
	"收起窗口（内容不丢失）": "ウィンドウをしまう（内容は失われません）",
	"收起的窗口 ({0})": "しまったウィンドウ ({0})",
	与主区互换: "メインエリアと入れ替え",
	"关闭浮层（内容保留）": "フローティングを閉じる（内容は保持）",
	"无法固定：窗口放不下": "固定できません：ウィンドウが小さすぎます",
	"无法固定：分屏数量已达上限": "固定できません：分割領域が上限に達しました",
	拖动调整大小: "ドラッグでサイズ変更",
	首页设置: "ホーム設定",
	问候语: "あいさつ",
	"Browser 应用": "ブラウザーアプリ",
	快捷入口: "クイック操作",
	隐藏快捷入口: "クイック操作を隠す",
	后退: "戻る",
	前进: "進む",
	停止加载: "読み込みを停止",
	网页地址: "ページアドレス",
	更多: "その他",
	"更多 · 当前会话 {0}": "その他 · 現在のセッション {0}",
	页面: "ページ",
	页内查找: "ページ内検索",
	缩小: "縮小",
	"页面缩放 {0}": "ページズーム {0}",
	"点击还原 100% · Ctrl+0": "クリックで 100% に戻す · Ctrl+0",
	放大: "拡大",
	用默认浏览器打开: "既定のブラウザで開く",
	交给系统里的浏览器: "システムのブラウザに渡す",
	清理该站点数据: "このサイトのデータを消去",
	"Cookie、localStorage、IndexedDB、Service Worker；缓存不动": "Cookie、localStorage、IndexedDB、Service Worker。キャッシュは残します",
	还没有可清理的站点: "消去できるサイトがまだありません",
	清除证书放行记忆: "証明書の例外記憶を消す",
	"「继续访问」在本会话内会被记住，这里可以立刻失效": "「続行」はこのセッション中だけ記憶されます。ここで無効にできます",
	还没有需要放行的站点: "例外にしたホストはまだありません",
	标签: "タブ",
	新建标签: "新しいタブ",
	在同一块分屏里开一个新标签: "このペインに新しいタブを開く",
	这块浏览器不支持新建标签: "このブラウザは新しいタブを開けません",
	临时会话标签: "一時セッションのタブ",
	"关掉即清空，不留站点数据": "閉じれば消え、サイトデータも残しません",
	临时会话在本版本不可用: "この版では一時セッションを使えません",
	恢复关闭的标签: "閉じたタブを復元",
	"呈现 · {0}": "表示 · {0}",
	分屏: "分割",
	当前: "現在",
	"与对话并存，比例可拖": "チャットと並び、比率はドラッグで変更",
	聚焦全屏: "フォーカス全画面",
	"内容铺满，对话退成窄条 · Ctrl+Shift+F，Esc 退出": "内容を全面に、チャットは細い帯へ · Ctrl+Shift+F、Esc で終了",
	悬浮窗: "フローティングウィンドウ",
	"可拖可缩的小窗，不动当前布局 · Ctrl+Shift+M 循环 · Ctrl+Shift+D 置底": "ドラッグ・リサイズできる小窓。レイアウトは動きません · Ctrl+Shift+M で循環 · Ctrl+Shift+D で背面へ",
	收起对话: "チャットを畳む",
	展开对话: "チャットを開く",
	"全屏时对话退成窄条，这里让它长高一点": "全画面ではチャットが帯になります。ここで高くできます",
	下载: "ダウンロード",
	下载列表: "ダウンロード一覧",
	收起下载列表: "ダウンロード一覧を閉じる",
	诊断: "診断",
	检查越权通道: "特権チャネルを検査",
	"验证网页拿不到 Tauri 接口（仅开发版）": "ページが Tauri API に届かないことを検証（開発版のみ）",
	还没有网页: "まだページがありません",
	菜单打开时网页暂时让位: "メニューを開いている間、ページは退避します",
	切换运行模式: "実行モードを切り替え",
	"配对后，手机可以接手这台电脑上的会话。": "ペアリングすると、このパソコンの会話をスマートフォンで引き継げます。",
	有设备等待确认配对: "ペアリングの確認を待っているデバイスがあります",
	待确认设备: "確認待ちのデバイス",
	"用 Sunday M 扫码后在这台电脑上确认配对。二维码 5 分钟内有效，每张仅供一台设备申请。": "Sunday M で QR コードを読み取り、このパソコンでペアリングを確認してください。QR コードの有効期限は 5 分間で、1 件につき 1 台のデバイスが申請できます。",
	"相机对不上焦时，复制配对码发到手机上粘贴也能连。": "カメラで読み取れないときは、ペアリングコードをコピーしてスマートフォンに貼り付けても接続できます。",
	"二维码生成失败。可以重试，或复制配对码。": "QR コードを表示できません。再試行するか、ペアリングコードをコピーしてください。",
	"复制失败，请手动选中配对码。": "コピーできませんでした。ペアリングコードを手動で選択してください。",
	复制配对码: "ペアリングコードをコピー",
	停止本次远程访问: "今回のリモートアクセスを停止",
	启动时自动开启远程访问: "起動時にリモートアクセスを自動で有効にする",
	"二维码 {0} 秒后失效": "QR コードはあと {0} 秒で無効になります",
	"二维码已过期，请重新生成": "QR コードの有効期限が切れました。再生成してください",
	生成配对二维码: "ペアリング用の QR コードを生成",
	重新生成: "再生成",
	文档列表读取失败: "ドキュメント一覧を読み込めませんでした",
	没有随包文档: "同梱ドキュメントがありません",
	"这个版本没有随包文档。": "このバージョンには同梱ドキュメントがありません。",
	"Wiki 是随安装包分发的只读文档；重装或更新后再看。": "Wiki はインストーラーに同梱される読み取り専用のドキュメントです。再インストールまたは更新後に表示されます。",
	进入方案: "プランを見る",
	"所有项目的方案都在这里 — 选一个项目进去看。": "すべてのプロジェクトのプランがここにあります。プロジェクトを選んで開いてください。",
	"还没有项目 — 先建一个项目，方案会写进它的「方案」文件夹。": "プロジェクトがまだありません。作成すると、プランはその「方案」フォルダーに書き込まれます。",
	先进入一个项目的方案: "先にプロジェクトのプランを開いてください",
	搜索位置: "場所を検索",
	"全局与各项目的记忆都在这里 — 选一个位置进去看。": "グローバルと各プロジェクトの記憶がここにあります。場所を選んで開いてください。",
	打开全局记忆: "グローバル記憶を開く",
	先进入一个位置: "先に場所を開いてください",
	"还没有项目 — 先建一个项目，资料库会把文件归到它下面。": "プロジェクトがまだありません。作成すると、ライブラリはファイルをその下に整理します。",
	"专题 · {0}": "トピック · {0}",
	未分类: "未分類",
	设计状态: "設計ステータス",
	草案: "草案",
	生效: "有効",
	已归档: "アーカイブ済み",
	已废弃: "廃止",
	实施状态: "実施ステータス",
	未实施: "未実施",
	实施中: "実施中",
	待验收: "受け入れ待ち",
	已验收: "受け入れ済み",
	专题: "トピック",
	保存信息: "情報を保存",
	复制全文: "全文をコピー",
	全部专题: "すべてのトピック",
	实施: "実施",
	排序: "並び順",
	最近修改: "最近の更新",
	"类型（可选）": "タイプ（任意）",
	"未分类 — 先写内容，之后再定": "未分類 — まず本文を書き、後で決める",
	"PRD · 产品需求文档": "PRD · 製品要件定義",
	"SPEC · 技术规范": "SPEC · 技術仕様",
	"DESIGN · 设计方案": "DESIGN · 設計案",
	"RESEARCH · 调研方案": "RESEARCH · 調査計画",
	"EXP · 实验方案": "EXP · 実験計画",
	"PLAN · 实施方案": "PLAN · 実施計画",
	"AUDIT · 审查方案": "AUDIT · 監査計画",
	"REPORT · 结果报告": "REPORT · 結果レポート",
	"ARCH · 架构设计": "ARCH · アーキテクチャ設計",
	"ADR · 架构决策记录": "ADR · アーキテクチャ決定記録",
	"RFC · 提案与讨论": "RFC · 提案と議論",
	"POC · 概念验证": "POC · 概念実証",
	"TEST · 测试方案": "TEST · テスト計画",
	"MIG · 迁移方案": "MIG · 移行計画",
	"SOP · 标准操作流程": "SOP · 標準作業手順",
	"RCA · 根因分析": "RCA · 根本原因分析",
	讨论: "議論",
	"和助手讨论这份方案的目标、范围与前提": "ゴール・範囲・前提をアシスタントと話し合う",
	审查: "レビュー",
	请助手审查方案的合理性与可行性: "計画の妥当性と実現可能性をレビューしてもらう",
	修订: "修正",
	"按新想法修订这份方案，不重复创建": "新しい考えでこの計画を修正し、重複して作らない",
	"按这份方案开工，在新会话里推进": "この計画で新しいセッションを開始する",
	检查落实情况: "実施状況を確認",
	对照方案核对实际做到了哪一步: "計画に対して実際どこまで進んだか確認する",
	"与 Agent 讨论": "エージェントと議論",
	审查方案: "計画をレビュー",
	"围绕它的目标、范围、约束与未答问题和我讨论；没定的事先问，不要替我拍板。": "ゴール・範囲・制約・未回答の問いについて私と話し合ってください。未確定のことはまず質問し、私の代わりに決めないでください。",
	"审查它的目标、范围、约束与可执行性，指出遗漏、矛盾与过度设计；有问题写回方案或同专题的审查记录，不只给口头评价。": "ゴール・範囲・制約・実行可能性をレビューし、抜け・矛盾・過剰設計を指摘してください。問題は口頭だけでなく、計画または同じトピックの監査記録に書き戻してください。",
	"按我这次的要求修订它：只改要求的部分，其余保持原样；有冲突的地方一并修正并告诉我。": "今回の要望どおりに修正してください。求められた部分だけを変え、他はそのままにします。矛盾があれば併せて直し、私に伝えてください。",
	"对照它核实实际落实情况：检查文件、测试与运行结果，逐条给出 PASS / PARTIAL / FAIL / UNVERIFIED / BLOCKED 和证据；没有证据的不算完成。": "実際の実施状況を計画と照合してください。ファイル・テスト・実行結果を確認し、各項目に PASS / PARTIAL / FAIL / UNVERIFIED / BLOCKED と根拠を付けてください。根拠のないものは完了としません。",
	"先用 read_file 读回这份方案（{0}）。": "まず read_file でこの計画を読み戻してください（{0}）。",
	"先用 read_file 读回这份方案，它属于项目「{0}」，存放在 {1}（当前项目之外，读取需要先申请访问批准）。": "まず read_file でこの計画を読み戻してください。プロジェクト「{0}」に属し、{1} にあります（現在のプロジェクト外のため、読み取りにはアクセス承認が必要です）。",
	"对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。": "リポジトリの現状と要件・手順を照合し、相違点は結論を記録して計画ファイルを更新してください。その後 execute-plan の手順でゴールと手順をこのセッションのチェックリストに入れ、順に進めてください。",
	"处理方案《{0}》。": "計画「{0}」に取り組みます。",
	"方案文件的修改写回它原来的位置，不要另建一份。": "計画ファイルの変更は元の場所に書き戻し、別のコピーを作らないでください。",
	当前环境不支持选择文件: "この環境ではファイルを選択できません",
	全局搜索: "全体検索",
	返回设置: "設定に戻る",
	配对码: "ペアリングコード",
	粘贴长码: "ペアリングコードを貼り付け",
	配对长码: "長いペアリングコード",
	还没有项目: "プロジェクトはまだありません",
	"项目保存工作目录、会话和运行配置。": "作業フォルダー、チャット、実行設定をプロジェクトにまとめます。",
	"在手机或平板上使用这台电脑。新设备只需配对一次。": "スマートフォンやタブレットからこのコンピューターを使えます。新しい端末のペアリングは一度だけです。",
	添加设备: "端末を追加",
	"暂时无法生成二维码：{0}": "QRコードを生成できませんでした：{0}",
	二维码已过期: "QRコードの有効期限が切れました",
	"只确认你刚才操作的设备。": "今操作している端末だけを確認してください。",
	新设备: "新しい端末",
	"设备标识 {0}": "端末ID {0}",
	"用 Sunday M 扫码，再回到这里确认设备。": "Sunday MでQRコードを読み取り、この画面で端末を確認してください。",
	"正在绘制二维码…": "QRコードを描画しています…",
	"二维码生成失败。可重试，或使用配对码。": "QRコードを描画できません。再試行するか、ペアリングコードを使ってください。",
	查看配对码: "ペアリングコードを表示",
	"{0} 已连接。": "{0}が接続されました。",
	"已确认 {0}，它会自动连接。": "{0}を承認しました。自動的に接続します。",
	"已拒绝 {0}。如果是你的设备，请生成新码。": "{0}を拒否しました。ご自分の端末の場合は新しいコードを生成してください。",
	"正在更新配对码…": "ペアリングコードを更新中…",
	"打开手机或平板上的 Sunday M，准备扫码。": "スマートフォンやタブレットでSunday Mを開き、コードを読み取ってください。",
	重新生成二维码: "新しいQRコードを生成",
	更多连接选项: "その他の接続オプション",
	刷新状态: "状態を更新",
	"没有收到配对码，请重试。": "ペアリングコードを受信できませんでした。再試行してください。",
	"无法处理这条配对申请，请刷新后重试。": "このペアリング要求を処理できません。更新して再試行してください。",
	配对完成: "ペアリング完了",
	"仅向可信设备出示，配对后此码失效": "信頼できる端末にのみ提示してください。ペアリング後は無効になります。",
	出示我的配对码: "自分のコードを表示",
	只与可信设备配对: "信頼できる端末とだけペアリングしてください",
	"在另一台设备上打开 Sunday，扫码连接这台电脑。": "別の端末で Sunday を開き、この PC のコードをスキャンします。",
	"在哪里找到配对码？": "ペアリングコードはどこ？",
	"在电脑上出示，手机或平板扫码": "PC に表示し、スマホやタブレットでスキャン",
	"在电脑的 Sunday 里打开「我的配对码」": "PC の Sunday で「自分のペアリングコード」を開きます。",
	"在电脑的「设备连接」里，点本机卡片上的「连接此设备」。": "PC の「デバイス接続」で、この PC の「このデバイスに接続」を選びます。",
	我的配对码: "自分のペアリングコード",
	或输入对方的配对码: "または相手のコードを入力",
	扫码配对: "スキャンしてペアリング",
	放大二维码: "QR コードを拡大",
	查看电脑配对码: "PC のコードを表示",
	"用手机或平板扫码，或复制完整配对码到另一台设备，再在出码电脑上确认。": "スマホやタブレットでスキャンするか、コード全体を別の端末にコピーして、コードを表示した PC で承認してください。",
	电脑配对码: "PC のペアリングコード",
	粘贴完整配对码: "コード全体を貼り付け",
	设备配对: "デバイスのペアリング",
	"请用另一台设备扫码，或复制下方配对码": "別の端末でスキャンするか、下のコードをコピーしてください。",
	"请输入电脑上显示的完整配对码。": "PC に表示されたコード全体を入力してください。",
	这台电脑: "この PC",
	连接其他设备: "別の端末に接続",
	配对: "ペアリング",
	配对帮助: "ペアリングのヘルプ",
	"等待确认超时，请重新配对。": "承認がタイムアウトしました。もう一度ペアリングしてください。",
	"正在打开相机…": "カメラを起動中…",
	用刚才的配对码重试: "同じコードで再試行",
	"二维码生成失败。请重试，或使用配对码。": "QR コードを作成できません。再試行するか、ペアリングコードをお使いください。",
	回到此窗口查看二维码: "このウィンドウに戻ると QR コードが表示されます。",
	"当前版本不能代这台设备取码。请在该设备上打开「设备连接」。": "この端末では取得できません。対象の端末で「デバイス接続」を開いてください。",
	显示配对码: "ペアリングコードを表示",
	"正在准备二维码…": "QR コードを準備中…",
	重置配对码: "ペアリングコードをリセット",
	连接此设备: "このデバイスに接続",
	设备连接: "デバイス接続",
	重新读取: "再読み込み",
	"配对码已更新，请再点一次复制。": "コードが更新されました。もう一度コピーしてください。",
	"正在读取配对码…": "ペアリングコードを取得中…",
	"复制失败，请手动选择配对码。": "コピーできません。コードを選択して手動でコピーしてください。",
	"这台电脑暂无可用配对码，请先处理电脑上的配对申请。": "PC で保留中のペアリング要求を処理してから、コードを取得してください。",
	"这台电脑当前未连接，无法读取它的配对码。": "PC に接続できないため、コードを取得できません。",
	"无法读取这台电脑的配对码，请确认电脑端支持此功能。": "コードを取得できません。PC がこの機能に対応しているか確認してください。",
	"正在使用另一台电脑，请切换后再读取配对码。": "この PC に切り替えてからコードを取得してください。",
	其他设备: "他のデバイス",
	这台手机: "このスマホ",
	还没有其他已配对设备: "ペアリング済みのデバイスはありません",
	"在对方电脑上打开「我的配对码」": "相手の PC で「自分のペアリングコード」を開きます。",
	"在对方电脑的 Sunday 中，点本机卡片上的「我的配对码」。": "相手の PC で Sunday を開き、「このデバイス」の「自分のペアリングコード」を選びます。",
	本机更多操作: "このデバイスの操作",
	修改密码: "パスワードを変更",
	远程桌面: "リモートデスクトップ",
	文件传输: "ファイル転送",
	已配对: "ペアリング済み",
	"已配对 · 远控密码已就绪": "ペアリング済み・パスワード設定済み",
	"已配对 · 当前连接": "ペアリング済み・接続中",
	"已配对 · 已连接": "ペアリング済み・接続済み",
	"已配对 · 当前使用": "ペアリング済み・使用中",
	撤销配对: "ペアリング解除",
	本机设备: "このデバイス",
	当前使用: "使用中",
	正在使用其他设备: "他のデバイスを使用中",
	切到本机: "このデバイスに切り替える",
	切换工作设备: "このデバイスに切り替える",
	后台保持连接: "バックグラウンドで接続を維持",
	"开启后会显示一条低优先级通知，减少系统在后台把连接挂起。": "優先度の低い通知を表示して、バックグラウンド接続の中断を防ぎます。",
	"选择在哪里工作：这台手机，或一台配对过的电脑。": "このスマホまたはペアリング済みの PC で作業できます。",
	更多操作: "その他の操作",
	断开: "切断",
	只撤回远控: "リモート操作のみを取り消す",
	剪贴板: "クリップボード",
	允许此设备同步剪贴板: "このデバイスにクリップボードの同期を許可",
	查看密码: "パスワードを表示",
	等待手机配对: "スマホのペアリングを待機中",
	等待连接密码就绪: "接続パスワードを準備中",
	允许连接本机: "この PC への接続を許可",
	本机已停止接受连接: "この PC への接続はオフです",
	允许其他设备连接本机: "他のデバイスからこの PC への接続を許可",
	"启动 Sunday 时自动允许连接本机": "Sunday の起動時に接続を受け付ける",
	"停止接受连接？已连接本机的设备会断开，正在接收的文件会中断。配对和启动设置不变。": "この PC への接続の受け付けを停止しますか？ 接続中のデバイスは切断され、ファイルの受信は中断されます。ペアリングと起動設定は変更されません。",
	本机配对码: "この PC のペアリングコード",
	输入对方配对码: "相手のペアリングコードを入力",
	允许连接本机并显示配对码: "この PC への接続を許可してコードを表示",
	"搜索供应商、网址或模型 ID": "プロバイダー、URL、モデル ID で検索",
	更多供应商: "その他のプロバイダー",
	常用: "よく使う",
	"{0} 个模型": "モデル {0} 件",
	显示更多: "さらに表示",
	"搜索模型 ID": "モデル ID を検索",
	"以字母或数字开头，可含点、下划线和短横线，最多 128 位": "先頭は英数字。ピリオド、アンダースコア、ハイフンを含む 128 文字まで。",
	已有服务: "起動済みサーバー",
	下载运行组件: "実行環境をダウンロード中",
	正在校验并准备组件: "実行環境を検証中",
	检查部署方案: "構成を確認中",
	正在加载模型: "モデルを読み込み中",
	"Strata 正在下载或加载模型": "Strata がモデルを準備中",
	下载显卡引擎: "GPU エンジンをダウンロード中",
	准备模型文件: "モデルファイルを準備中",
	正在校验本机模型: "ローカルモデルを検証中",
	"含约 0.9 GB 的视觉配套文件，本次只启用文本。": "約 0.9 GB の画像処理用ファイルを含みます。今回はテキストのみを使用します。",
	正在准备: "準備中",
	无需下载模型: "モデルのダウンロードは不要",
	本地服务: "ローカルサーバー",
	本地模型: "ローカルモデル",
	此设备: "このデバイス",
	"仅预览，不会安装或启动模型。": "プレビューのみ。モデルのインストールや起動は行いません。",
	"可以先返回，任务会在后台继续。": "前の画面に戻っても準備は続きます。",
	"停止将中断当前生成，保留模型文件和配置。": "停止すると生成中の応答は中断されます。ファイルと設定は残ります。",
	已在模型目录中: "追加済み",
	添加到模型目录: "カタログに追加",
	模型来源: "モデルの種類",
	预计下载: "ダウンロード見込み",
	磁盘可用: "空き容量",
	原文件: "元のファイル",
	"另需下载显卡引擎，大小未计入上方估算。": "GPU エンジンは別途ダウンロードが必要です。上記の容量には含まれません。",
	运行组件目录: "実行環境のフォルダー",
	模型文件夹: "モデルのフォルダー",
	重新选择: "選び直す",
	下载并启动: "ダウンロードして起動",
	启动: "起動",
	可用空间不足: "空き容量が足りません",
	"用显卡和内存协同推理。先看下载量，再决定是否启动。": "GPU とメインメモリを併用します。起動前にダウンロード容量を確認できます。",
	模型版本: "モデルの種類",
	"检查不下载模型。缺少 Strata 组件时需下载约 64 MB。": "確認時にモデルはダウンロードされません。Strata のコンポーネントがない場合は約 64 MB のダウンロードが必要です。",
	查看部署计划: "構成を確認",
	"直接读取本机 GGUF，不复制原文件。请选择可信来源的模型。": "信頼できる GGUF ファイルを選択してください。元のファイルはコピーされません。",
	运行方式: "実行方式",
	"首次启动需下载运行组件。": "初回起動時に実行環境をダウンロードします。",
	"选择 GGUF": "GGUF を選択",
	连接正在运行的服务: "起動済みサーバーに接続",
	"仅查询本机的模型列表。请确认服务可信，模型实际在本地运行。": "この端末上のモデル一覧だけを確認します。信頼できるサーバーでモデルがローカル実行されているか確認してください。",
	检测模型: "モデルを検索",
	"仅添加所选型号，不切换当前对话。": "現在の会話は切り替えず、選択したモデルのみ追加します。",
	最近运行: "最近使ったモデル",
	准备启动: "起動準備",
	已添加本地模型: "ローカルモデルを追加しました",
	管理本地模型: "ローカルモデルの管理",
	无需填写: "不要",
	保存失败: "保存できませんでした",
	"选择已有账号的服务，或在这台电脑上运行模型。": "お使いのサービスに接続するか、この端末でモデルを実行できます。",
	供应商与模型: "プロバイダーとモデル",
	调用台: "プレイグラウンド",
	模型与供应商视图: "モデルとプロバイダーの表示",
	"服务的模型列表已改变，请重新检测。": "サーバーのモデル一覧が変わりました。再度確認してください。",
	部署千问: "Qwen を実行",
	"导入 GGUF": "GGUF を追加",
	连接服务: "接続",
	可用显存: "空き VRAM",
	可用内存: "空きメモリ",
	工具调用通过: "ツール呼び出しに成功しました",
	正在验证工具调用: "ツール呼び出しを確認中",
	"未通过工具测试，仍可用于对话。": "ツールの確認には失敗しましたが、会話はできます。",
	"检测未完成，请稍后重试。": "確認が完了しませんでした。後でもう一度お試しください。",
	"用于 Agent": "Agent で使用",
	"添加后，在对话的模型列表中选择它。不会替换当前模型。": "追加後、チャットのモデル一覧から選択してください。現在のモデルは変更されません。",
	"占用更小，适合先在这台电脑上试用。": "必要な容量が少なく、このパソコンでの最初のお試しに向いています。",
	"使用更高精度的权重，需要更多空间。": "より高精度な重みを使うため、必要な容量が増えます。",
	未获取到设备信息: "デバイス情報を取得できませんでした",
	更改: "変更",
	"目录不可用，请重新选择。": "このフォルダーは使えません。選び直してください。",
	"更改目录不会移动已有模型。": "フォルダーを変更しても既存のモデルは移動しません。",
	"Agent 工具调用": "Agent ツール",
	"用随机样本验证模型能否调用工具并读回结果，不读取你的文件。": "ランダムなサンプルでツールの呼び出しと結果の読み取りを確認します。個人ファイルにはアクセスしません。",
	重新检测: "再確認",
	验证工具调用: "ツール呼び出しを確認",
	"加入模型目录后即可在 Agent 对话中选择。是否能使用工具取决于模型。": "カタログに追加すると Agent のチャットで選べます。ツール対応はモデルによって異なります。",
	"无法连接 Hugging Face 时，可优先使用 hf-mirror.com 镜像。": "Hugging Face に接続できない場合は hf-mirror.com を優先できます。",
	优先使用镜像: "ミラーを優先",
	"此模型已停用。请先在模型目录中启用，再到对话里选择。": "カタログでこのモデルを有効にしてからチャットで選択してください。",
	"在对话的模型列表中选择此模型即可。": "チャットのモデル一覧からこのモデルを選択してください。",
	不使用: "未使用",
	"仅用 CPU": "CPU のみ",
	"估计为 SSD": "SSD と推定",
	"使用 hf-mirror.com 镜像": "hf-mirror.com を使う",
	"可用内存或系统提交额度不足，请先关闭闲置应用。": "メモリまたはコミット可能量が不足しています。使っていないアプリを終了してください。",
	含运行组件: "ランタイムを含む",
	层数: "レイヤー数",
	"已有同名文件或目录异常，请更改文件夹。": "同名ファイルがあるか、フォルダーを利用できません。別のフォルダーを選んでください。",
	"当前显示本地清单，可切回 Hugging Face 重试。": "ローカル一覧を表示中。Hugging Face に戻して再試行できます。",
	"当前显示本地清单，可切换到 hf-mirror.com 重试。": "ローカル一覧を表示中。hf-mirror.com で再試行できます。",
	"按固定版本下载。实际占用与驱动和输入长度有关。": "固定バージョンを取得。使用量はドライバーと入力長により変わります。",
	无法访问: "アクセス拒否",
	"无法读取内存余量，请刷新后重新检查。": "空きメモリを確認できません。更新して再試行してください。",
	智能推荐: "おすすめ",
	暂不适合: "適合しません",
	未连接: "未接続",
	本机已有: "保存済み",
	"本机已有文件，启动前重新校验。": "保存済みファイルを起動前に再検証します。",
	本机推荐: "この端末におすすめ",
	"机械硬盘可以使用，改用 SSD 可缩短加载时间。": "HDD でも使えます。SSD の方が読み込みが速くなります。",
	查看更多: "もっと見る",
	模型大小: "モデル容量",
	"模型磁盘空间不足，请更改文件夹。": "モデル用の容量が不足しています。別のフォルダーを選んでください。",
	正在下载并校验模型: "モデルをダウンロードして検証中",
	正在连接: "接続中",
	版本已核对: "バージョン一致",
	筛选模型: "モデルの絞り込み",
	线程: "スレッド",
	编程: "コード",
	请求受限: "利用制限中",
	轻量: "軽量",
	"运行组件或临时目录所在磁盘空间不足。": "ランタイムまたは一時ファイル用の容量が不足しています。",
	适合本机: "端末に適合",
	预计内存: "推定 RAM",
	预计新增磁盘占用: "追加ディスク容量",
	预计显存: "推定 VRAM",
	"内存按完整权重留量，另为驱动保留至少 1 GiB 显存。": "モデル全体の RAM とドライバー用に少なくとも 1 GiB の追加 VRAM を見込みます。",
	"推荐基于当前可用资源。实际兼容性以启动结果为准。": "現在の空き容量に基づく目安です。実際の互換性は起動時に確認できます。",
	使用镜像: "ミラーを使う",
	完成听写: "音声入力を完了",
	语音输入: "音声入力",
	轻量中文: "軽量中国語",
	中英混说: "中国語・英語",
	"请允许 Sunday 使用麦克风后重试。": "Sunday にマイクの使用を許可してから、もう一度お試しください。",
	"没有找到麦克风，请连接后重试。": "マイクが見つかりません。接続してから、もう一度お試しください。",
	"此版本暂不支持本地听写。": "このバージョンではローカル音声入力を利用できません。",
	"麦克风不可用，请检查设备后重试。": "マイクを利用できません。デバイスを確認してから、もう一度お試しください。",
	"下载中断，请检查网络或 Sunday 代理设置。": "ダウンロードが中断されました。接続または Sunday のプロキシ設定をご確認ください。",
	"无法保存语音包，请检查磁盘空间和写入权限。": "音声パックを保存できません。空き容量と書き込み権限をご確認ください。",
	"语音包校验失败，请重新下载。": "音声パックの検証に失敗しました。再ダウンロードしてください。",
	"没有听清，请靠近麦克风再试一次。": "音声を認識できません。マイクに近づいてもう一度お試しください。",
	"本机识别超时，请稍后重试。": "音声入力がタイムアウトしました。しばらくしてからもう一度お試しください。",
	"无法启动本地听写，请重试。": "ローカル音声入力を開始できません。もう一度お試しください。",
	"请帮我整理今天的会议记录。": "今日の議事録をまとめてください。",
	"语音输入 · 右键管理语音包": "音声入力 · 右クリックで音声パックを管理",
	本地听写: "ローカル音声入力",
	正在连接麦克风: "マイクに接続中",
	正在听写: "音声入力中",
	正在整理文字: "認識結果を処理中",
	取消听写: "音声入力をキャンセル",
	"下载后可离线听写。只在本机识别，不保存录音。": "ダウンロード後はオフラインで利用できます。音声はこのデバイス内だけで処理され、保存されません。",
	"普通话 · 低占用": "標準中国語・低メモリ",
	"中文与英文 · 自动标点": "中国語と英語・自動句読点",
	开始听写: "入力開始",
	下载进度: "ダウンロードの進行状況",
	关闭面板后可继续下载: "パネルを閉じても続行します",
	"说完点完成，文字会放进输入框，不会自动发送。": "「完了」で入力欄に追加します。自動送信はしません。",
	"正在加载语音包，可以直接说话。": "音声パックを読み込んでいます。そのまま話し始めてください。",
	连续语音: "連続音声入力",
	"自动分段，文字保存在本机，不保存录音。": "発話を自動で区切ります。端末にテキストを保存し、音声は保存しません。",
	"无法在本机保存语音文字，请检查磁盘空间和写入权限。": "文字起こしを端末に保存できません。空き容量と書き込み権限を確認してください。",
	"每轮自动分段，只留在本地。": "発話ごとの区切りをこの端末に保持します。",
	下载连续语音组件: "発話検出をダウンロード",
	正在听你说: "聞き取っています",
	"说完停一下，即可开始下一句。点完成会写入草稿。": "発話の間に短く間を置いてください。「完了」で下書きに入ります。",
	保留已完成的文字: "完了したテキストを残す",
	语音设置: "音声設定",
	语音识别: "音声認識",
	语音播报: "音声読み上げ",
	"下载语音模块，在本机听写和播报。也可以稍后在设置里下载。": "音声モジュールをダウンロードすると、この端末で音声入力と読み上げを利用できます。後から設定でもダウンロードできます。",
	"下一步：语音": "次へ：音声",
	"把麦克风里的话转成文字。": "マイクで話した内容を文字に変換します。",
	"用 sunday 的声音读出回复。": "sunday の声で返信を読み上げます。",
	"此设备不支持此语音模块。": "この端末はこの音声モジュールに対応していません。",
	"正在启动下载…": "ダウンロードを開始しています…",
	正在后台准备语音模块: "バックグラウンドで音声モジュールを準備中",
	另一项下载正在进行: "別のダウンロードが進行中です",
	"正在检查下载状态…": "ダウンロード状況を確認中…",
	"暂时无法准备语音模块，请重试。": "音声モジュールを準備できませんでした。もう一度お試しください。",
	"下载{module}": "{module}をダウンロード",
	示例语音: "音声サンプル",
	"你好，欢迎来到 sunday": "你好，欢迎来到 sunday",
	"示例语音暂不可用。": "音声サンプルを再生できません。",
	"随应用附带，无需下载模型。": "アプリに同梱されています。モデルのダウンロードは不要です。",
	"离开这里，下载也会继续。可在设置的语音页面查看进度。": "この画面を閉じてもダウンロードは続きます。音声設定で進み具合を確認できます。",
	"下载被拒绝，请检查权限后重试。": "ダウンロードが拒否されました。権限を確認してもう一度お試しください。",
	"无法读取语音下载状态，请重试。": "音声のダウンロード状況を確認できませんでした。もう一度お試しください。",
	"约 {size} 下载量": "ダウンロード：約 {size}",
	下载大小待确认: "ダウンロードサイズは未確定です",
	"已下载 {received} / {total}": "ダウンロード済み：{received} / {total}",
	"已缓存，无需下载": "キャッシュ済み・ダウンロード不要",
	"安装{module}": "{module}をインストール",
	"共享模型 {size}，CUDA 运行组件待定": "共有モデル {size}、CUDA ランタイムのサイズは未確定",
	应用与组件: "アプリとコンポーネント",
	"下载在后台继续，随时回来查看。": "ダウンロードはバックグラウンドで続行します。",
	"{count} 个任务进行中": "{count} 件が進行中",
	语音能力与应用更新: "音声モジュールとアプリの更新",
	文件下载: "ファイル",
	链接与浏览器文件: "リンク・ブラウザーから",
	"粘贴下载链接，或拖到这里": "ダウンロードリンクを貼り付け・ドロップ",
	"进行中 {count}": "進行中 {count}",
	"已完成 {count}": "完了 {count}",
	筛选文件下载: "ダウンロードの絞り込み",
	总速度: "合計速度",
	总量待确认: "合計サイズは未確定",
	下载设置: "ダウンロード設定",
	下载详情: "ダウンロードの詳細",
	同时下载: "同時ダウンロード",
	同时下载数量: "同時ダウンロード数",
	失败重试: "再試行",
	失败重试次数: "再試行回数",
	全局限速: "全体の速度制限",
	全局下载限速: "全体のダウンロード速度制限",
	保存设置: "設定を保存",
	开始下载: "ダウンロード",
	下载链接: "ダウンロードURL",
	更多选项: "オプション",
	下载默认保存位置: "既定のダウンロード先",
	自动使用链接中的文件名: "リンクのファイル名を使用",
	并行数量: "接続数",
	本次限速: "速度制限",
	下载限速: "ダウンロード速度制限",
	"SHA-256（可选）": "SHA-256（任意）",
	下载完成后自动校验: "ダウンロード後に自動検証",
	线路: "接続経路",
	下载线路: "ダウンロード経路",
	未命名下载: "名称未設定",
	双击打开文件: "ダブルクリックで開く",
	暂停下载: "ダウンロードを一時停止",
	继续下载: "ダウンロードを再開",
	展开下载详情: "ダウンロードの詳細を表示",
	收起下载详情: "ダウンロードの詳細を閉じる",
	单任务限速: "このファイルの速度制限",
	下载速度限制: "ダウンロード速度制限",
	优先下载: "優先してダウンロード",
	校验文件: "ファイルを検証",
	还没有完成的文件: "完了したファイルはありません",
	还没有下载记录: "ダウンロード履歴はありません",
	当前没有进行中的文件: "進行中のファイルはありません",
	"完成的文件会保留在这里。": "完了したファイルはここに表示されます。",
	"粘贴链接，或从浏览器开始下载。": "リンクを貼り付けるか、ブラウザーからダウンロードしてください。",
	"约 {count} 秒": "残り約 {count} 秒",
	"约 {count} 分钟": "残り約 {count} 分",
	等待传输: "転送待ち",
	"下载失败，请检查链接或稍后重试": "ダウンロードに失敗しました。リンクを確認するか、後で再試行してください。",
	正在下载: "ダウンロード中",
	正在校验: "検証中",
	已是最新版本: "最新バージョンです",
	安装更新: "更新をインストール",
	停止: "停止",
	准备: "準備",
	不限速: "無制限",
	"自动（跟随加速）": "自動",
	直接连接: "直接接続",
	当前代理: "現在のプロキシ",
	"{count} 个": "{count} 件",
	"{count} 次": "{count} 回",
	下载失败: "失敗",
	待恢复: "再開待ち",
	跳过这段: "この返答をスキップ",
	停止播报: "読み上げを停止",
	继续播报: "読み上げを再開",
	"暂时无法控制播报。": "読み上げを操作できません。",
	暂无可用的实时模型: "利用できるリアルタイムモデルはありません",
	语音与字幕: "音声と字幕",
	配置模型: "モデルを設定",
	字幕: "字幕",
	加入下载: "ダウンロードに追加",
	已加入下载: "ダウンロードに追加済み",
	查看下载: "ダウンロードを表示",
	返回本地模型: "ローカルモデルに戻る",
	"正在提交…": "送信中…",
	下载已暂停: "ダウンロードを一時停止しました",
	可继续下载: "ダウンロードを再開できます",
	下载完成: "ダウンロード完了",
	下载已取消: "ダウンロードを取り消しました",
	"下载完成后继续启动。": "ダウンロードが終わると起動します。",
	准备并启动: "準備して起動",
	"链接已填入，点「加入下载」": "リンクを入力しました。「ダウンロードに追加」を選択してください",
	"Tide 初版 · 256K 上限。首次下载约 26.8 GB 权重，已有文件自动复用。下载完成后继续部署。": "Tide 初版 · 最大 256K。初回は約 26.8 GB の重みをダウンロードします。既存のファイルは再利用し、ダウンロード後にデプロイを続けます。",
	保留上次配置: "前回の設定を使用",
	切换: "切り替え",
	"会停止 {active}，再启动 {target}": "{active} を停止し、{target} を起動します",
	当前模型: "現在のモデル",
	所选模型: "選択したモデル",
	切换并启动: "切り替えて起動",
	未启动: "未起動",
	切换会停止当前模型: "切り替えると現在のモデルが停止します",
	切换将停止当前模型: "切り替えると現在のモデルが停止します",
	"原模型不会重新下载。预计大小仅含缺少的模型配套；运行组件另计，本机已有文件待校验。": "元のモデルは再ダウンロードしません。見積もりは不足しているモデルファイルのみで、ランタイムは別です。既存ファイルは確認待ちです。",
	"原模型不会重新下载。本机已有的文件和运行组件待校验。": "元のモデルは再ダウンロードしません。既存ファイルとランタイムは確認待ちです。",
	已用时: "経過時間",
	开始对话: "チャットを開始",
	当前文件: "現在のファイル",
	当前阶段: "現在の段階",
	"当前页面无法打开对话，请在模型目录中选择此模型。": "このページではチャットを開けません。モデル一覧で選択してください。",
	"新会话将直接使用此模型。": "新しいチャットでこのモデルを使用します。",
	最近使用: "最近使用",
	"未找到已启用的本地模型，请刷新目录后重试。": "有効なローカルモデルが見つかりません。モデル一覧を更新してください。",
	"未能创建新会话，请重试。": "チャットを作成できませんでした。再試行してください。",
	未能完成: "完了できませんでした",
	本机原文件: "元のローカルファイル",
	"本机已有，待校验": "ローカルに存在、確認待ち",
	本机模型: "ローカルモデル",
	模型文件: "モデルファイル",
	模型文件与已有下载保留: "モデルファイルと既存のダウンロードを保持",
	模型文件总进度: "モデルファイル全体の進捗",
	模型配套已在本机: "モデルファイルは取得済み",
	模型配套文件: "必要なモデルファイル",
	正在下载模型: "モデルをダウンロード中",
	正在创建对话: "チャットを作成中",
	正在读取设备: "デバイス情報を取得中",
	正在选择下载来源: "ダウンロード元を選択中",
	"添加后开始新会话，不会替换其他会话的模型。": "追加後に新しいチャットを開始します。他のチャットのモデルは変わりません。",
	添加并开始对话: "追加してチャットを開始",
	"继续使用上次的模型。不需要重新选择文件或配置。": "前回のモデルをそのまま使用します。ファイルの再選択や再設定は不要です。",
	"请先创建一个项目，再开始对话。": "まずプロジェクトを作成してからチャットを開始してください。",
	需要下载: "ダウンロードが必要",
	预计下载模型文件: "モデルの推定ダウンロード量",
	预计下载运行组件: "ランタイムの推定ダウンロード量",
	下载明细: "ダウンロードの詳細",
	模型状态暂时无法刷新: "モデル状態を一時的に取得できません",
	"正在重试；此提示不代表模型已停止。": "再試行中です。モデルが停止したことを意味しません。",
	"上次状态：运行中": "前回の状態：実行中",
	模型状态待刷新: "モデル状態の更新待ち",
	"Easy Net · 统一下载": "Easy Net · 統合ダウンロード",
	上下文未知: "コンテキスト長不明",
	"下载、导入、发现或连接模型后，即可在这里管理。": "モデルのダウンロード、インポート、検出、接続後にここで管理できます。",
	下载中断: "ダウンロード中断",
	下载模型: "モデルをダウンロード",
	下载状态待刷新: "ダウンロード状態の更新待ち",
	个已加载结果: "件の結果",
	为这台电脑推荐: "この PC へのおすすめ",
	主文件: "メインファイル",
	"仅从库中移除这条记录？": "ライブラリの記録のみ削除しますか？",
	仅显示模型文件: "モデルファイルのみ表示",
	仅移除记录: "記録のみ削除",
	你的模型库还是空的: "モデルライブラリは空です",
	使用服务: "サービスを使用",
	"使用本机原文件，不重复下载或复制。": "既存のローカルファイルを再ダウンロード・コピーせずに使用します。",
	全部来源: "すべてのソース",
	全部模型: "すべてのモデル",
	"共有配套与其他模型的文件将保留。": "共有依存ファイルや他のモデルのファイルは保持されます。",
	准备中: "準備中",
	删除模型文件: "モデルファイルを削除",
	加载更多: "さらに読み込む",
	原位置仍有副本: "元の場所にコピーが残っています",
	"原始文件不会删除。": "元のファイルは削除されません。",
	原生上下文: "ネイティブコンテキスト",
	发现常用服务: "一般的なサービスを検出",
	发现模型: "モデルを検出",
	"在线搜索官方、社区与不同版本": "公式・コミュニティ版をオンライン検索",
	"在线目录 · 官方与社区版本": "オンラインカタログ · 公式・コミュニティ版",
	大小部分未知: "一部のファイルサイズが不明",
	导入所选: "選択項目をインポート",
	导入模型: "モデルをインポート",
	"已移除记录；以下文件未能删除": "レコードを削除しました。次のファイルは削除できませんでした",
	以下文件已保留: "次のファイルは保持されました",
	"已移动模型；原位置仍有副本": "モデルを移動しました。元の場所にコピーが残っています",
	打开拖放区: "ドロップ領域を開く",
	"扫描常见模型目录，也可以选择任意文件夹。": "一般的なモデルフォルダをスキャンするか、任意のフォルダを選択します。",
	扫描本机: "この PC をスキャン",
	"找到适合你的模型，或从已有文件与服务开始。": "自分に合うモデルを見つけるか、既存のファイルやサービスから始めましょう。",
	拖入模型文件或文件夹: "モデルファイルまたはフォルダをドロップ",
	"接入正在运行的推理服务，无需重新下载权重。": "実行中の推論サービスに接続し、重みの再ダウンロードを省略します。",
	搜索任意模型或仓库: "モデルやリポジトリを検索",
	搜索文件: "ファイルを検索",
	显示所有文件: "すべてのファイルを表示",
	"未在常用端口发现服务，可输入端口进行检测。": "一般的なポートでサービスが見つかりません。ポートを入力して確認してください。",
	未找到匹配模型: "一致するモデルがありません",
	未找到可导入的模型文件: "インポート可能なモデルファイルが見つかりません",
	未配置引擎: "エンジン未設定",
	本机服务: "ローカルサービス",
	查找本机已有模型: "既存のローカルモデルを探す",
	查看分支与版本: "ブランチとバージョンを表示",
	检测: "確認",
	模型库: "モデルライブラリ",
	模型库状态待刷新: "ライブラリ状態の更新待ち",
	模型链接: "モデルリンク",
	正在扫描: "スキャン中",
	正在移动: "移動中",
	正在移动文件: "ファイルを移動中",
	正在获取: "取得中",
	"正在获取版本与文件…": "バージョンとファイルを取得中…",
	正在识别: "解析中",
	正在读取模型库: "ライブラリを読み込み中",
	此来源暂不可用: "このソースは一時的に利用できません",
	"此模型已加入供应商，请先从供应商移除后再删除模型记录。": "このモデルはプロバイダーに登録されています。ライブラリ記録を削除する前に登録を解除してください。",
	"永久删除此模型的文件？": "このモデルのファイルを完全に削除しますか？",
	"没有符合当前硬件及 Agent 上下文要求的已验证推荐。仍可浏览所有模型。": "現在のハードウェアと Agent のコンテキスト要件を満たす確認済みの推奨モデルがありません。すべてのモデルは閲覧できます。",
	版本: "バージョン",
	由运行引擎或外部服务管理: "推論エンジンまたは外部サービスが管理",
	移动失败: "移動に失敗",
	移动完成: "移動完了",
	移动文件: "ファイルを移動",
	等待实际进度: "実際の進捗を待機中",
	"管理已有模型和部署配置。": "既存のモデルとデプロイ設定を管理します。",
	管理文件: "ファイル管理",
	"粘贴仓库或具体文件链接，识别实际版本与文件。": "リポジトリやファイルのリンクを貼り付けて、実際のバージョンとファイルを確認します。",
	统一下载: "統合ダウンロード",
	继续: "再開",
	获取失败: "取得失敗",
	获取完成: "取得完了",
	获取模型: "モデルを取得",
	"获取模型不会自动启动。运行兼容性由模型文件和实际引擎确认。": "モデルを取得しても自動起動しません。実行互換性はモデルファイルと推論エンジンで確認します。",
	设为主文件: "メインファイルに設定",
	"访问此仓库可能需要平台授权。": "このリポジトリへのアクセスにはプラットフォームの認証が必要な場合があります。",
	识别链接: "リンクを解析",
	读取任务状态: "タスク状態を取得中",
	进入模型库: "モデルライブラリを開く",
	连接所选模型: "選択したモデルに接続",
	连接本机服务: "ローカルサービスに接続",
	选择扫描目录: "スキャンするフォルダを選択",
	选择文件: "ファイルを選択",
	选择文件夹: "フォルダを選択",
	选择本机模型文件或文件夹: "ローカルモデルのファイルやフォルダを選択",
	通过链接获取: "リンクから取得",
	部署配置: "デプロイ設定",
	配套文件: "依存ファイル",
	重新加入: "再追加",
	链接下载: "リンクからダウンロード",
	首选: "最優先のおすすめ",
	运行上下文: "実行時コンテキスト",
	状态待刷新: "状態の更新待ち",
	正在加载: "読み込み中",
	"请先停止当前模型，再修改部署配置。": "現在のモデルを停止してからデプロイ設定を変更してください。",
	"推荐基于固定硬件配置。实际兼容性以启动结果为准。": "推奨はハードウェアの固定仕様に基づきます。実際の互換性は起動時に確認されます。",
	建议上下文: "推奨コンテキスト",
	正在执行: "実行中",
	等待你确认: "確認を待っています",
	子代理执行中: "サブエージェント実行中",
	执行失败: "実行に失敗しました",
	最近活动: "最近のアクティビティ",
	暂无消息: "メッセージはまだありません",
	正在发送: "送信中",
	发送失败: "送信失敗",
	接收结果待确认: "受信結果の確認待ち",
	确认接收结果: "受信結果を確認",
	重新编辑: "再編集",
	"1 个附件": "添付ファイル 1 件",
	"{0} 个附件": "添付ファイル {0} 件",
	成功: "成功",
	正在工作中: "作業中",
	正在输入中: "入力中",
	空闲中: "待機中",
	电脑离线: "PC オフライン",
	delegationBoard: "タスクリスト",
	delegationEmpty: "実行中の委任なし",
	delegationUnavailable: "タスクの状態を取得できません",
	delegationLoading: "タスクを読み込み中",
	delegationRefresh: "更新",
	delegationClose: "閉じる",
	delegationMore: "もっと見る",
	delegationStageComplete: "段階完了",
	delegationOutcomePending: "成果確認待ち",
	delegationViewTask: "タスクを見る",
	delegationComplete: "完了",
	delegationFailed: "失敗",
	delegationCancelled: "キャンセル済み",
	delegationSkipped: "スキップ済み",
	delegationPaused: "一時停止",
	delegationWaiting: "確認待ち",
	delegationQueued: "待機中",
	delegationUnconfirmed: "未確認",
	delegationAccepted: "受理済み",
	delegationReceiptPending: "受信待ち",
	delegationReceiptAccepted: "委任済み",
	delegationRunning: "実行中",
	delegationBack: "タスク一覧に戻る",
	delegationOpenSession: "会話を開く",
	delegationProgress: "進捗",
	delegationCreated: "タスクを委任済み",
	待办: "予定",
	sundayHistoryReset: "会話をリセット",
	sundayHistoryResetDetail: "過去の会話は削除せずに保存します。委任したタスクは継続されます。",
	sundayHistoryResetConfirm: "保存してリセット",
	sundayArchiveDelete: "削除",
	sundayArchiveRestore: "復元",
	sundayArchiveRestored: "復元済み",
	sundayArchiveRestoredDetail: "概要を Markdown として現在のコンテキストに追加しました。会話は変更されません。",
	sundayArchiveDeleteConfirm: "この履歴を完全に削除しますか？元に戻せません。現在の会話には影響しません。",
	sundayArchiveConfirmDelete: "削除を確定",
	sundayArchiveGenerating: "要約を生成中…",
	sundayArchiveDigest: "要約",
	sundayArchiveSummary: "要約を表示",
	sundayArchiveOriginal: "原文を表示",
	sundayHistoryArchives: "会話の履歴",
	sundayHistoryLoading: "読み込み中…",
	sundayHistoryEarlier: "以前の履歴を表示",
	sundayHistoryEmpty: "保存された履歴はありません",
	sundayHistoryBusy: "Sunday は作業中です。現在の会話が終了してから再試行してください。",
	sundayHistoryRetry: "再試行",
	sundayHistoryUnavailable: "履歴を読み込めません",
	sundayCenterProfile: "プロフィール編集",
	sundayCenterActive: "進行中",
	sundayCenterInstructions: "カスタム指示",
	sundayCenterInstructionsHint: "個人アシスタントのみ対象。プロジェクト会話には影響しません。次のターンから適用されます。",
	sundayCenterInstructionsPlaceholder: "例：短く返信し、重要なことは知らせてください。"
}, Fs = {
	反馈: "Feedback",
	反馈问题: "Report a problem",
	复制并打开反馈页: "Copy and open feedback",
	仅复制: "Copy only",
	"以下是可编辑的报错草稿。GitHub 反馈为公开内容，请检查是否包含隐私信息。不会自动提交。": "This editable draft is for a public GitHub issue. Check it for private information. Nothing is submitted automatically.",
	反馈草稿: "Feedback draft",
	"已复制反馈草稿。": "Feedback draft copied.",
	"已复制。请在 GitHub 粘贴并提交反馈。": "Copied. Paste and submit your report on GitHub.",
	"已复制，但未能打开反馈页。请手动打开链接。": "Copied, but the feedback page could not be opened. Open the link manually.",
	"复制失败，请手动选中草稿复制。": "Copy failed. Select and copy the draft manually.",
	诊断详情: "Diagnostic details",
	查看诊断详情: "View diagnostic details",
	完整诊断信息: "Full diagnostic message",
	"填写后优先使用此代理。留空时自动使用 Easy Net 已连接的代理，再尝试 Windows 手动系统代理；均未设置时直连。直连地址保持直连，网页界面仍遵循系统设置。": "This proxy takes priority. Leave it blank to use the connected Easy Net proxy, then the Windows manual system proxy, or connect directly if neither is set. Bypass addresses always connect directly. Web pages follow system settings.",
	网络代理管理: "Network proxy management",
	"Easy Net 导航": "Easy Net navigation",
	连接由你掌控: "Your connection, your way",
	代理连接: "Proxy connection",
	"仅控制 Easy Net 本地代理，不会自动修改 Windows 系统代理。": "Controls the local Easy Net proxy, not the Windows system proxy.",
	"切换中…": "Switching…",
	代理未就绪: "Proxy not ready",
	代理连接路径: "Proxy connection path",
	暂无地址: "No address yet",
	代理下载速度波形: "Proxy download speed chart",
	"正在收集代理流量…": "Sampling proxy traffic…",
	"代理未连接，未采样": "Not connected; no traffic samples",
	实时代理流量: "Live proxy traffic",
	公网出口位置: "Public egress location",
	节点名称不是公网出口位置: "A node label is not its verified public egress location.",
	"下载（实时）": "Download (live)",
	"上传（实时）": "Upload (live)",
	节点选择: "Select a node",
	按节点名称中的地区筛选: "Filter by region in the node name",
	亚洲: "Asia",
	美洲: "Americas",
	信号: "Signal",
	路由模式: "Routing mode",
	"按规则分流访问流量（推荐）": "Route traffic by rules (recommended)",
	"送入 Easy Net 的连接统一使用全局线路。": "Connections sent to Easy Net use the global route.",
	"送入 Easy Net 的连接直接访问，不经订阅节点。": "Connections sent to Easy Net bypass subscription nodes.",
	"开启代理后可切换路由模式。": "Connect the proxy to change routing modes.",
	订阅管理: "Manage subscriptions",
	我的订阅: "My subscription",
	"更新于 {time}": "Updated {time}",
	本地导入的配置: "Locally imported configuration",
	还没有订阅: "No subscription yet",
	"正在读取节点…": "Reading nodes…",
	"出口 IP 未检测": "Egress IP not checked",
	不经过订阅节点: "Bypasses subscription nodes",
	此选中线路会阻止连接: "This selected route blocks connections",
	等待代理返回线路信息: "Waiting for proxy route details",
	开启代理后加载线路: "Connect to load routes",
	"按延迟估算，第 {level} 档": "Estimated from latency, level {level}",
	"测试 {node} 的延迟": "Test latency for {node}",
	当前分组没有可选线路: "No routes in the current group",
	没有匹配的线路: "No matching routes",
	选择最快: "Choose fastest",
	未测速: "Not tested",
	"测速中…": "Testing…",
	未检测: "Not checked",
	"正在读取网络状态…": "Reading network status…",
	"未启用模型（{0}）": "Disabled models ({0})",
	"更新信息已刷新，请确认后重新下载。": "Update details were refreshed. Confirm before downloading again.",
	已保存模型选择: "Model choice saved",
	全局约束已保存: "Global instructions saved",
	需要准备: "Needs setup",
	此设备不支持: "Unsupported on this device",
	状态不可用: "Status unavailable",
	"没有可用的实时模型。请先在模型与供应商设置中配置。": "No realtime model is available. Set one up in Models and providers.",
	"已保存的模型不可用。请选择一个可用模型。": "Your saved model is unavailable. Choose an available model.",
	打开语音设置: "Voice settings",
	朗读桌面字幕: "Read desktop subtitles aloud",
	"请不要使用控制字符，且不超过 2000 字。": "Use up to 2,000 characters, without control characters.",
	约束有未保存的修改: "Unsaved instructions",
	保存约束: "Save instructions",
	语音识别模块: "Speech recognition",
	语音播报模块: "Speech playback",
	音色工坊依赖: "Voice Workshop dependencies",
	"Sunday 更新": "Sunday update",
	"Sunday 下载": "Sunday downloads",
	正在读取状态: "Reading status",
	待下载: "Not downloaded",
	正在解包: "Extracting",
	下载未完成: "Download incomplete",
	工坊正在训练: "Training in Voice Workshop",
	此设备暂不支持: "Not supported on this device",
	未开始: "Not started",
	正在移交安装: "Starting installer",
	"连接暂不可用，正在重新读取": "Connection unavailable. Retrying…",
	"已下载并校验，待安装": "Verified · ready to install",
	"已知缺件 {size}，另有组件大小待确认": "{size} needed · other component sizes pending",
	部分组件大小待确认: "Some component sizes are unknown",
	"还需下载 {size}": "{size} to download",
	"当前文件 {received} / {total}": "Current file {received} / {total}",
	"已接收 {received}，总量待确认": "{received} received · total unknown",
	正在停止: "Stopping",
	"下载未完成，请重试。": "Download incomplete. Try again.",
	"网络中断，可重试。": "Connection interrupted. You can retry.",
	"无法写入，请检查空间或权限。": "Can't write. Check disk space and permissions.",
	"文件未通过校验，请重试。": "Verification failed. Try again.",
	"已有任务正在进行，请稍后重试。": "A task is already running. Try again shortly.",
	正在校验安装包: "Verifying installer",
	"离开这里，下载也会继续。可在「下载」或语音设置查看进度。": "Downloads continue after you leave. Check progress in Downloads or Voice settings.",
	下载阶段未完成: "Download failed",
	文件校验未完成: "Verification incomplete",
	解包未完成: "Extraction incomplete",
	代理: "Proxy",
	加速: "Acceleration",
	互联: "Device links",
	网络检查: "Network check",
	"网络与 DNS": "Network & DNS",
	连接: "Connections",
	防护: "Protection",
	高级与记录: "Advanced & logs",
	"听得到，也看得到共享画面。": "Microphone and screen sharing are ready.",
	"麦克风就绪，正在等待共享画面。": "Microphone ready. Waiting for the shared screen.",
	"已收到共享画面，正在准备麦克风。": "Screen received. Getting the microphone ready.",
	"正在准备麦克风和共享画面。": "Getting the microphone and screen sharing ready.",
	"未收到共享屏幕的第一帧，实时模式已停止。": "Realtime stopped because no screen frame arrived.",
	实时模式模型: "Realtime model",
	"请在更多中选择可用的实时模型。": "Choose an available realtime model in More.",
	"所选模型下次进入生效。": "Your model choice applies the next time you enter realtime mode.",
	"实时模式使用所选模型 {0}，会开启整屏共享和麦克风。": "Realtime uses {0} and turns on full-screen sharing and your microphone.",
	"正在共享整屏。结束实时模式可停止共享。": "Sharing your entire screen. End realtime mode to stop sharing.",
	"屏幕画面和识别文字会发送至 OpenCode Go；麦克风音频留在本机。": "Screen images and transcribed text are sent to OpenCode Go. Microphone audio stays on this device.",
	"无法读取实时模式模型。": "Could not load realtime models.",
	"无法保存实时模式模型。": "Could not save the realtime model.",
	实时模型选项: "Realtime model options",
	"使用本地 Tide": "Use local Tide",
	"使用 OpenCode Go 会发送所选共享画面和语音转写；麦克风音频留在本机。": "OpenCode Go receives the selected shared view and speech transcripts. Microphone audio stays on this device.",
	"使用 OpenCode Go": "Use OpenCode Go",
	"进入后共享整个屏幕并启用麦克风。使用本地 Tide 时，实时输入输出只在本机处理。": "Realtime shares your entire screen and uses your microphone. With local Tide, realtime input and output stay on this device.",
	语音: "Voice",
	正在朗读: "Reading aloud",
	"显存不足，请释放显存后重试": "Not enough GPU memory. Free some and try again.",
	关闭本地听写: "Close local dictation",
	朗读回复: "Read aloud",
	"本机合成，正文不上传": "Local speech. Your text stays on this device.",
	下载并朗读: "Download & play",
	正在校验语音包: "Verifying speech pack",
	正在下载语音包: "Downloading speech pack",
	语音包进度: "Voice pack progress",
	检查语音包: "Checking voice pack",
	上一句: "Previous sentence",
	下一句: "Next sentence",
	朗读音色: "Voice",
	朗读语气: "Delivery",
	朗读速度: "Speed",
	等待下一句: "Ready for the next turn",
	正在合成语音: "Preparing audio",
	继续朗读: "Resume",
	暂停朗读: "Pause",
	停止朗读: "Stop reading",
	此版本暂不支持本机朗读: "Local reading is unavailable on this version.",
	这条回复没有可朗读的正文: "No prose to read in this reply.",
	"回复过长，暂时无法朗读": "This reply is too long to read aloud.",
	"语音包下载中断，请检查网络": "Download interrupted. Check your connection.",
	语音包安装空间不足: "Not enough space for the voice pack.",
	"语音包校验失败，请重新下载": "Voice pack is damaged. Download it again.",
	未能安装语音包: "Could not install voice pack.",
	"朗读中断，请重试": "Playback stopped. Try again.",
	月白: "Luna",
	春禾: "Iris",
	青屿: "Kai",
	澄川: "River",
	随文变调: "Expressive",
	自然: "Natural",
	轻柔: "Gentle",
	明快: "Bright",
	沉稳: "Steady",
	好奇: "Curious",
	sunday: "sunday",
	"sunday · 情感合成": "sunday · Expressive",
	"轻量合成 · CPU": "Lightweight · CPU",
	舒缓: "Relaxed",
	常速: "Normal",
	轻快: "Brisk",
	"显存不足，请释放显存或改用轻量音色": "Not enough GPU memory. Free some space or use a lightweight voice.",
	后台模型: "Background model",
	跟随聊天模型: "Follow chat model",
	"后台模型不可用时，使用当前或最近的聊天模型。": "If the background model is unavailable, use the current or most recent chat model.",
	继续配置: "Continue setup",
	自定义服务: "Custom service",
	选择预设: "Choose a preset",
	"自动整理记忆，并在会话中使用。": "Automatically organize memory and use it in conversations.",
	代理偏好: "Agent preferences",
	偏好: "Preferences",
	"这些偏好适用于整个工作台，可随时在设置中调整。": "These preferences apply across the workspace. You can change them in Settings.",
	默认审批: "Default approvals",
	主动记忆: "Active memory",
	"例如：用中文回复，并在修改文件前说明计划。": "For example, reply in English and explain your plan before editing files.",
	直接开始: "Start now",
	"稍后配置，直接开始": "Start now, set up later",
	配置进度: "Setup progress",
	连接第一个模型: "Connect your first model",
	"正在检查并保存…": "Checking and saving…",
	验证并继续: "Verify and continue",
	"这里只检查模型列表，不发送聊天请求。服务没有模型列表时，可先保存，实际可用性以聊天为准。": "This checks the model list without sending a chat request. If the service has no model list, you can still save it. Try a chat to confirm it works.",
	会话模式: "Conversation mode",
	轻度: "Light",
	中等: "Medium",
	高强度: "High",
	完成配置: "Finish setup",
	"无法打开会话：{0}": "Could not open the conversation: {0}",
	新人引导: "Getting started",
	打开工作目录: "Open a working folder",
	发送第一条消息: "Send your first message",
	连接聊天模型: "Connect a chat model",
	选一个工作目录: "Choose a working folder",
	"选择已有项目打开会话，也可以用其他文件夹新建项目。": "Choose an existing project to open a conversation, or create a project from another folder.",
	"选一个文件夹作为项目。Sunday 会一起创建并打开第一个会话。": "Choose a folder for your project. Sunday will create and open your first conversation.",
	"输入你想做的事，或把下面的示例填入输入框。": "Type what you want to do, or add the example below to the message box.",
	去输入: "Start typing",
	新人引导已完成: "Getting started complete",
	"你可以在当前会话里继续工作。": "You can keep working in this conversation.",
	请选择模型服务: "Select a model service",
	配置聊天模型: "Configure a chat model",
	"选择你已有账号的服务，或添加兼容 OpenAI 接口的服务。": "Choose a service you have an account with, or add an OpenAI-compatible service.",
	模型服务: "Model service",
	服务名称: "Service name",
	"填写服务商提供的模型 ID": "Enter the model ID provided by the service",
	"获取 API Key": "Get an API key",
	服务文档: "Service documentation",
	稍后配置: "Set up later",
	"自定义（兼容 OpenAI）": "Custom (OpenAI-compatible)",
	"选择模型服务并填写 API Key": "Select a model service and enter an API key",
	"开始使用 Sunday": "Get started with Sunday",
	"无法退出 Sunday。请完全退出应用，让安装程序继续。": "Sunday could not exit. Quit the app completely to let the installer continue.",
	交互内容: "Interactive content",
	"关掉卡片不会中断下载，可以继续用 Sunday；点左上角的更新图标回来看进度。": "Closing this card keeps the download running in the background — carry on with Sunday and click the update icon in the upper-left corner to see the progress.",
	"安装包已下载并校验；点「立即安装」后 Sunday 会退出，装好后自动打开。": "The installer is downloaded and verified. “Install now” quits Sunday and reopens it when the installation finishes.",
	更新已就绪: "Update ready",
	查看代码: "View source",
	"交互内容运行失败，可查看代码或重试": "Interactive content failed. View the source or retry.",
	"交互内容过大，请缩小后重试": "Interactive content is too large. Reduce its size and retry.",
	"交互内容未能加载，可查看代码或重试": "Interactive content could not load. View the source or retry.",
	成稿: "Draft",
	编辑成稿: "Edit draft",
	说明: "Note",
	信息: "Information",
	提示: "Tip",
	注意: "Attention",
	警告: "Warning",
	" · 依赖保留": "· Dependencies retained",
	" · 待审核 {0}": "· Pending review {0}",
	" 个": " items",
	" 个记录": "records",
	" 分组": "Grouping",
	" 子代理时间线": "Subagent Timeline",
	" 时间线": "Timeline",
	" 条": " entries",
	" 的记录": "Records of",
	" 输入框": "Input box",
	"# Sub-agent 委派指南\n在此编写自然语言指令，将注入到主 Agent 系统提示词中…": "# Sub-agent Delegation Guide Write natural language instructions here that will be injected into the main Agent system prompt word...",
	"# 全局约束\n对所有项目生效的指令。项目级 AGENTS.md 会在此基础上叠加…": "# Global constraints are directives that are effective for all projects. The project-level AGENTS.md will be overlaid on top of this...",
	"# 输入：{0}": "# Input: {0}",
	"# 输出：{0}": "# Output: {0}",
	"# 项目级约束\n项目专属指令，会叠加在全局约束之上…": "# Project-level constraints Project-specific instructions will be superimposed on global constraints...",
	"(项目根)": "(project root)",
	"* 或工具名，多个用 | 分隔": "* or tool name, multiple separated by |",
	"+ 添加节点": "+ Add node",
	"+ 添加输入": "+ Add input",
	"+ 添加输出": "+ Add output",
	"+ 输入端口": "+ input port",
	"+ 输出端口": "+ output port",
	"AGENTS.md · 移动端全局规则": "AGENTS.md · Mobile global rules",
	"AGENTS.md 内容": "AGENTS.md content",
	"AGENTS.md 已保存": "AGENTS.md saved",
	"AI 创意": "AI Creativity",
	"AI 模式": "AI mode",
	"AI（兼容）": "AI (compatible)",
	"API 地址": "API address",
	"API 基础 URL": "API base URL",
	"API 基础 URL 必须与所选供应商一致": "API base URL must match the selected provider",
	"API 配置": "API configuration",
	"Agent 保护区域": "Agent protection area",
	"Agent 工具": "Agent tool",
	"Agent 生成": "Agent generation",
	"Agent 锁定了这段内容": "Agent has locked this content",
	"Core App Server 连接失败": "Core App Server connection failed",
	"DuckDuckGo 本地代理端口": "DuckDuckGo local proxy port",
	"DuckDuckGo 本地代理端口（可选）": "DuckDuckGo local proxy port (optional)",
	"Enter 续列表 · Tab 缩进": "Enter to continue the list · Tab to indent",
	"GPL/AGPL 组件以独立进程运行、仓库不携带代码；LamTools 仅按固定 JSON 契约调用（详见 docs/web-search-module.md）。": "GPL/AGPL components run as independent processes, and the repository does not carry code; LamTools is only called according to a fixed JSON contract (see docs/web-search-module.md for details).",
	"HTTP 代理": "HTTP proxy",
	"ISO 时间": "ISO time",
	"JSON 文件与模板": "JSON files and templates",
	"Linux 直接运行本机命令，不提供 Windows shell 选择。": "Linux runs native commands directly and does not provide a Windows shell option.",
	"MCP 工具名": "MCP tool name",
	"MCP 工具名不能为空": "MCP tool name cannot be empty",
	"Markdown 笔记工作区": "Markdown note workspace",
	"Python 脚本": "Python script",
	"Python 脚本（兼容）": "Python script (compatible)",
	"Python 表达式": "Python expressions",
	"RAG 不可用": "RAG not available",
	"SKILL.md 正文，加载后应遵循的指引": "SKILL.md text, guidelines to be followed after loading",
	"Study 未启用": "Study is not enabled",
	"Sub Agent 思考模式": "Sub Agent thinking mode",
	"Sub Agent 模型": "Sub Agent Model",
	"Sunday 工作区": "Sunday workspace",
	"Sunday 设置": "Sunday settings",
	"URL 不能为空": "URL cannot be empty",
	"Web Search 引擎": "Web Search Engine",
	"[…截断，仅显示尾部…]\n": "[...truncated, only the tail is shown...]",
	"^子代理\\s+(.+?)\\s+({0})\\s*[：:]\\s*([\\s\\S]+)$": "^Sub-agent\\s+(.+?)\\s+({0})\\s*[::]\\s*([\\s\\S]+)$",
	"^子代理\\s+(.+?)\\s+({0})\\s*。?\\s*$": "^Sub-agent\\s+(.+?)\\s+({0})\\s*. ?\\s*$",
	"at（ISO 时间）": "at (ISO time)",
	"baidu（百度，国内可达）": "baidu (Baidu, reachable in China)",
	"bing（必应中文）": "bing (Bing Chinese)",
	"command (Shell 命令)": "command (Shell command)",
	"command 不能为空": "command cannot be empty",
	"ddg（DuckDuckGo，海外）": "ddg (DuckDuckGo, overseas)",
	"hook 失败时阻断执行": "Block execution when hook fails",
	"hooks.json 内容": "hooks.json content",
	"hooks.json 当前无法解析（不是合法 JSON），已取消保存。请先到「原始配置」视图修复后再添加 Hook。": "hooks.json currently cannot be parsed (not a legal JSON) and has been canceled. Please go to the \"Original Configuration\" view to repair and then add Hook.",
	"http (HTTP 请求)": "http (HTTP request)",
	"load_context.jsonc · 移动端全局加载规则": "load_context.jsonc · Mobile terminal global loading rules",
	"mcp (MCP 工具)": "mcp (MCP tool)",
	"prompt (内联提示)": "prompt (inline prompt)",
	"websearch.jsonc 内容": "websearch.jsonc content",
	"y = x * 2（输入端口名当变量，给输出端口名赋值）": "y = x * 2 (use the input port name as a variable and assign a value to the output port name)",
	"{0} {1}": "{0} {1}",
	"{0} {1} {2}": "{0} {1} {2}",
	"{0} {1} 失败{2}": "{0} {1} failed {2}",
	"{0} {1} 详情": "{0} {1} details",
	"{0} {1}{2}": "{0} {1}{2}",
	"{0} · 文件保留": "{0} · File retention",
	"{0} · 项目设置": "{0} · Project settings",
	"{0} › {1}编辑 {2}": "{0} › {1}Edit {2}",
	"{0} › 编辑 {1}": "{0} › Edit {1}",
	"{0} 个工具": "{0} tools",
	"{0} 个文件": "{0} files",
	"{0} 个文件 · {1}": "{0} files · {1}",
	"{0} 个进程 · {1} 个运行中": "{0} processes · {1} running",
	"{0} 会话操作": "{0} session operation",
	"{0} 分段": "{0} segment",
	"{0} 分钟前": "{0} minutes ago",
	"{0} 天前": "{0} days ago",
	"{0} 学习进度 {1}%": "{0} learning progress {1}%",
	"{0} 小时前": "{0} hours ago",
	"{0} 开关": "Toggle {0}",
	"{0} 成果操作": "{0} result operation",
	"{0} 文本预览": "{0} text preview",
	"{0} 文档": "{0} Documentation",
	"{0} 次调用": "{0} calls",
	"{0} 段": "{0} segment",
	"{0} 的操作": "Operation for {0}",
	"{0} 的格式工具": "Formatting tools for {0}",
	"{0} 的过程": "Process for {0}",
	"{0} 秒": "{0} seconds",
	"{0} 至 {1}": "{0} to {1}",
	"{0} 行": "{0} rows",
	"{0} 详情": "{0} details",
	"{0} 附件操作": "{0} attachment operation",
	"{0} 项 · 文件保留": "{0} items · File retained",
	"{0} 项目操作": "{0} project operations",
	"{0}/.lam/config/subagent/settings.json": "{0}/.lam/config/subagent/settings.json",
	"{0}/{1} 在线": "{0}/{1} online",
	"{0}s 后重试：{1}": "Retry after {0}s: {1}",
	"{0}{1}": "{0}{1}",
	"{0}关闭 {1}": "{0} off {1}",
	"{0}内容": "{0} content",
	"{0}分": "{0} points",
	"{0}原上下文已保留": "{0}The original context has been retained",
	"{0}向 {1} 发送消息": "{0} sent a message to {1}",
	"{0}天": "{0} days",
	"{0}小时": "{0} hours",
	"{0}必须是正数": "{0} must be a positive number",
	"{0}接收 {1} 的消息": "{0} receives message from {1}",
	"{0}操作": "{0} operation",
	"{0}月{1}日": "{0} month {1} day",
	"{0}标题": "{0} title",
	"{0}说明": "{0} Description",
	"{0}运行详情": "{0} operation details",
	"{0}颜色节点": "{0} color node",
	"{0}（{1}–{2}）": "{0} ({1}–{2})",
	"{0}（当前配置）": "{0} (current configuration)",
	"{0}，不可点击": "{0}, not clickable",
	"{0}，打开子代理面板": "{0}, open subagent panel",
	"· 优先级": "· Priority",
	"· 历史": "· History",
	"· 对话": "· Dialogue",
	"· 将自动添加模板内模型": "· In-template models will be added automatically",
	"· 已登录": "· Logged in",
	"· 来源：": "· Source:",
	"· 运行": "· Run",
	通过: "Passed",
	"。注入顺序：先全局约束（.lam/core/config/AGENTS.md），再本文件，两者相加。全局约束在「设置 → 上下文」内编辑。": ". Injection order: first global constraints (.lam/core/config/AGENTS.md), then this file, and add the two. Global constraints are edited in \"Settings → Context\".",
	"「{0}」文件夹里的方案 — 点开读全文，就绪后开工。": "The plan in the \"{0}\" folder - click to read the full text and start working when ready.",
	"」将被删除": "\"will be deleted\"",
	"」将被删除，且无法恢复。": "\" will be deleted and cannot be restored.",
	"」文件夹里的方案 — 点开读全文，就绪后开工。": "\"The plan in the folder - click to read the full text and start working when ready.",
	"」文件夹；写好后就出现在这里。 方案是一篇普通的 Markdown 文档，你也可以直接新建一篇来写。": "\"Folder; it will appear here after writing. The plan is an ordinary Markdown document, you can also create a new one to write.",
	"」还有没保存的内容，离开就会丢掉。": "\"There are unsaved contents and they will be lost when you leave.\"",
	"一个 Step 是一次模型响应及其后续工具结果；默认保留 0 个 Step，历史会全部汇总；随后程序会将最新 20 条用户指令原文追加为编号的“Recent user messages”段落。令牌预算不足时较早条目会静默丢弃。": "A Step is a model response and its subsequent tool results; 0 Steps are retained by default, and the history will be summarized; then the program will append the original text of the latest 20 user instructions as numbered \"Recent user messages\" paragraphs. Older entries are silently discarded when the token budget is insufficient.",
	"一个本地优先的 Agent 工作台：管理会话、记忆与自动化任务， 你的数据与配置都留在本机。": "A local-first Agent Workbench: Manage sessions, memories, and automated tasks, while your data and configuration stay local.",
	一句话说明这个技能的用途: "Explain the purpose of this skill in one sentence",
	一次性: "Disposable",
	"一次性触发器需要 at 时间": "One-time trigger requires at time",
	上一步: "Previous step",
	上一页附件: "Attachment on previous page",
	上下文: "Context",
	"上下文 {0}（{1}）": "Context {0} ({1})",
	"上下文、输出、Temperature 与高级适配": "Context, Output, Temperature and Advanced Adaptation",
	上下文占用: "Context occupied",
	上下文压缩: "Context compression",
	上下文已压缩: "Context compressed",
	上下文窗口: "Context window",
	上下文菜单: "Context menu",
	"上传中…": "Uploading...",
	上传失败: "Upload failed",
	"上传失败 {0} 个 — {1}": "Upload failed {0} — {1}",
	上传文件: "Upload file",
	"上传文件，或让助手把要留存的产出归入资料库。": "Upload files, or ask the assistant to save outputs to the library.",
	上移: "Move up",
	"上移 {0}": "Move up {0}",
	上级目录: "Parent directory",
	上页: "Previous page",
	下一个模式: "Next mode",
	下一页附件: "Next page attachment",
	下次: "Next time",
	下移: "Move down",
	"下移 {0}": "Move down {0}",
	"下载 {0}%": "Download {0}%",
	下载中: "Downloading",
	"下载中…": "Downloading...",
	下载安装包: "Download the installation package",
	"下载完成 100%": "Download completed 100%",
	"下载完成后点击「立即安装」。": "After downloading, click \"Install Now\".",
	"下载完成后请先退出 Sunday，再运行安装包完成升级。": "After downloading, please exit Sunday before running the installation package to complete the upgrade.",
	下页: "Next page",
	不使用代理的地址: "Address without proxy",
	不可用: "Not available",
	不归档: "Not archived",
	不迭代: "Not iterating",
	全部星级: "All ratings",
	按最低星级筛选: "Filter by minimum rating",
	不限: "No limit",
	"与运行时的确认通道已断开，恢复连接后才能提交选择。": "The confirmation channel to the runtime has been disconnected and the selection cannot be submitted until the connection is restored.",
	个: "indivual",
	"个 · 工作流 revision": "Individual · Workflow revision",
	个产物: "products",
	个人: "Personal",
	个文件: "files",
	个条目: "items",
	个模型: "models",
	"个模型，可来自多个供应商": "models, can be from multiple vendors",
	个节点: "nodes",
	中: "Medium",
	"中止（默认）": "Abort (default)",
	中继: "Relay",
	"中继.{0}": "Relay.{0}",
	中继点: "Relay point",
	中间产物: "Intermediate product",
	"中（默认）": "Medium (default)",
	"为 {0} 添加第一个模型": "Adding first model for {0}",
	"为不同工作模式配置模型可用的工具。": "Tools available for configuring models for different working modes.",
	"为供应商添加一个可调用的模型。": "Add a callable model for suppliers.",
	主导航: "Main navigation",
	主界面: "Main interface",
	主题: "Theme",
	"主题会即时同步到当前 Sunday 界面。": "The theme will be instantly synchronized to the current Sunday interface.",
	"主题和密度只影响当前 Sunday 界面。": "Theme and density only affect the current Sunday interface.",
	主题预设: "Theme Presets",
	"之后可在 Sunday 设置中继续添加供应商、模型或调整权限模式。": "You can continue to add suppliers, models or adjust permission modes in the Sunday settings later.",
	事件: "Event",
	"事件 · {0}": "Event · {0}",
	"事件审计（": "Event Audit (",
	事件类型: "Event type",
	"事件类型，如 artifact.changed": "Event type, such as artifact.changed",
	"事件触发器需要 event_type": "Event trigger requires event_type",
	于: "in",
	产品发布: "Product Release",
	产物: "Product",
	人工任务: "Human task",
	人工任务已提交: "Human task has been submitted",
	人工协作: "Human collaboration",
	人工审批: "Human approval",
	"仅在需要时暴露给 Agent": "Exposed to Agent only when needed",
	"仅展示用户、中间产物与产物三类。移除只改变成果库状态，不删除文件。": "Only three categories of users, intermediate products and products are displayed. Removing only changes the status of the results library and does not delete the files.",
	"仅支持 .zip 安装包：{0}": "Only .zip installation package is supported: {0}",
	仅用于建立设备信任: "Only used to establish device trust",
	从一个新会话开始: "Starting from a new session",
	"从左侧文件树打开一篇笔记。": "Open a note from the file tree on the left.",
	"从左侧添加一个模型供应商，开始使用 Sunday。": "Add a model provider from the left to start using Sunday.",
	从当前环境导入: "Import from current environment",
	从成果库移除: "Remove from results library",
	"从成果库移除 (": "Removed from repository (",
	"从成果库移除 {0}": "Remove {0} from the artifact library",
	"从成果库移除？": "Remove from results library?",
	从收藏移除: "Remove from favorites",
	从此处另开会话: "Open a new session from here",
	从此节点运行: "Run from this node",
	"从此节点运行…": "Running from this node...",
	"从第 {0} 行": "From line {0}",
	从设备文件中选择: "Select from device file",
	从资料库移除: "Remove from library",
	代码: "Code",
	代码开发: "Code Development",
	任务: "Task",
	"任务 {0}…": "Task {0}...",
	"任务创建后，这里会显示每次运行的时间与结果。": "After the task is created, the time and results of each run will be displayed here.",
	任务已处理: "Task processed",
	任务数量: "Number of tasks",
	任务标题: "Task title",
	任务类型: "Task type",
	"任务类型 {0}": "Task type {0}",
	"任务类型“{0}”重复，请保留一条。": "Task type \"{0}\" is duplicated, please keep one.",
	"任务运行中，请先停止任务再分叉": "The task is running, please stop the task before forking.",
	"任务运行中，请先停止任务再回退": "The task is running, please stop the task first and then roll back.",
	"任务运行中，请先停止任务再编辑": "The task is running, please stop the task before editing.",
	任务页签: "Task tab",
	份方案: "plan",
	优先级: "Priority",
	"优先级 {0}": "Priority {0}",
	会参与激活: "Will participate in activation",
	会话: "Session",
	会话与项目: "Sessions and Projects",
	会话已重命名: "Session renamed",
	会话操作: "Session operations",
	会话标题: "Session title",
	估算: "Estimated",
	位置: "Location",
	低: "Low",
	余烬渐变: "Ember Gradient",
	作为引导发送: "Sent as boot",
	"使用官方模板自动填充连接信息和模型。": "Use official templates to automatically populate connection information and models.",
	"使用选定模型生成结果。": "Generate results using the selected model.",
	"使用默认应用打开？": "Open with default app?",
	"例如 C:\\certs\\root-ca.pem": "For example C:\\certs\\root-ca.pem",
	"例如 deepseek-v4-flash": "e.g. deepseek-v4-flash",
	"例如 http://127.0.0.1:7890": "For example http://127.0.0.1:7890",
	"例如 localhost,127.0.0.1,::1,.example.com,*.corp.com": "For example, localhost,127.0.0.1,::1,.example.com,*.corp.com",
	"例如：Free": "For example: Free",
	"例如：Review 最近 24 小时的提交，总结可能引入的 bug 和修复建议": "For example: Review the submissions in the last 24 hours, summarizing possible bugs and repair suggestions",
	"例如：invoice.created": "For example: invoice.created",
	"例如：quality >= 0.8": "For example: quality >= 0.8",
	"例如：代码审查": "Example: Code Review",
	"例如：偏好": "Example: Preferences",
	"例如：导出显示进度": "For example: Export shows progress",
	"例如：我的供应商": "Example: My supplier",
	"例如：手机项目": "For example: mobile phone project",
	"例如：每日同步": "Example: Daily synchronization",
	"例如：用户偏好.md": "Example: UserPreferences.md",
	"例如：迭代计划": "Example: Iteration Plan",
	供应商: "Provider",
	供应商列表: "Supplier list",
	供应商名称: "Supplier name",
	供应商已删除: "Supplier deleted",
	供应商已更新: "Supplier updated",
	供应商已添加: "Supplier added",
	供应商空状态: "Supplier empty status",
	供应商详情: "Supplier details",
	供应商配置: "Supplier configuration",
	依赖: "Dependencies",
	依赖就绪: "Dependencies ready",
	依赖未知: "Unknown dependency",
	依赖缺失: "Missing dependency",
	侧栏滚动条: "Sidebar scroll bar",
	拖动调整左侧栏宽度: "Drag to resize the left column",
	便签: "Notes",
	"便签.{0}": "Note.{0}",
	保存: "Save",
	保存中: "Saving",
	"保存中…": "Saving...",
	"保存为所有项目的全局基线；项目可单独覆盖。": "Saved as global baseline for all projects; projects can be overridden individually.",
	保存供应商: "Save supplier",
	"保存冲突，请选择处理方式": "Saving conflict, please choose a processing method",
	"保存冲突：远端版本已更新。请选择采用远端，或保留本地后重试。": "Save conflict: The remote version has been updated. Please choose to use the remote one, or keep it local and try again.",
	保存到: "Save to",
	"保存到全局配置 ~/.lam/core/config/subagent/guide.md。项目级配置请在项目设置内编辑。留空保存则恢复为内置默认。CLI：core subagent guide show/set/edit --scope global": "Save to global configuration ~/.lam/core/config/subagent/guide.md. Project-level configuration should be edited within the project settings. Leave it blank and save to restore to the built-in default. CLI: core subagent guide show/set/edit --scope global",
	"保存到项目配置 {0}/.lam/config/subagent/guide.md。留空保存则移除项目级配置，回退到继承的全局 / 内置默认。CLI：core subagent guide show/set/edit --scope project --work-root <root>": "Saving to project configuration {0}/.lam/config/subagent/guide.md. Save as blank to remove the project-level configuration and fall back to the inherited global/built-in defaults. CLI: core subagent guide show/set/edit --scope project --work-root <root>",
	"保存到项目配置 {0}/.lam/config/subagent/settings.json。": "Save to project configuration {0}/.lam/config/subagent/settings.json.",
	"保存后将移除当前项目覆盖，恢复继承全局策略。": "After saving, the current project override will be removed and the global policy inheritance will be restored.",
	"保存后新发起的模型、MCP 与命令调用立即按新设置走；已连接的 MCP 服务与已运行的后台命令需重启应用。": "Newly initiated model, MCP and command calls after saving will immediately follow the new settings; connected MCP services and running background commands need to be restarted.",
	"保存在此设备的应用私有 SQLite 配置中。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。": "Saved in the app's private SQLite configuration for this device. Please edit project-level rules in \"Project Settings → Project\", and the two will be added together to inject system prompt words.",
	"保存在此设备的应用私有 SQLite 配置中，全局规则叠加到本机工作区。": "Saved in this device's app-private SQLite configuration, global rules are overlayed to the local workspace.",
	"保存失败，修改仍保留在当前编辑器。": "Saving failed, modifications remain in the current editor.",
	"保存失败：{0}": "Save failed: {0}",
	"保存失败：{0}。你的草稿仍保留，请核对重合区域。": "Save failed: {0}. Your draft is still there, please check the overlapping areas.",
	"保存失败：笔记已被更新，你的草稿仍保留。": "Save failed: The note has been updated and your draft remains.",
	保存工作流: "Save workflow",
	"保存工作流（有未保存修改）": "Save workflow (with unsaved modifications)",
	保存并切换: "Save and switch",
	保存并继续: "Save and continue",
	保存成员: "Save members",
	保存模型: "Save model",
	保存触发器: "Save trigger",
	保存配置: "Save configuration",
	保持电脑运行: "Keep your computer running",
	工作时防止自动熄屏: "Keep the display on while working",
	"任务执行或实时会话期间保持屏幕开启。工作结束后恢复系统设置，手动锁屏和熄屏不受影响。": "Keep the display on during tasks and realtime sessions. Normal display timeout resumes when work ends. You can still lock the screen or turn it off manually.",
	"保留最近的 Step": "Keep the most recent Step",
	保留本地修改并用远端版本号重试保存: "Keep local modifications and try saving again with remote version number",
	保留本地并重试: "Keep local and try again",
	信任: "Trust",
	修改于: "Modified on",
	"修改后需重启后端生效。": "The backend needs to be restarted after modification to take effect.",
	"修改范围：原 {0} 行起，新 {1} 行起": "Modification range: starting from the original {0} line, starting from the new {1} line",
	候选结论: "Candidate conclusion",
	值: "value",
	"停止失败：{0}": "Stop failed: {0}",
	停止工作流: "Stop workflow",
	停止运行: "Stopped running",
	"停止运行（子代理仍在运行）": "Stopped (subagent is still running)",
	停用: "Disable",
	"停用失败：{0}": "Deactivation failed: {0}",
	允许工作目录外: "Allow outside working directory",
	允许手机控制这台电脑: "Allow phone to control this computer",
	允许访问工作目录以外: "Allow access outside working directory",
	"允许读写工作目录之外的路径。": "Allow reading and writing of paths outside the working directory.",
	先保存工作流再排队: "Save workflow before queuing",
	先保存工作流再运行: "Save the workflow before running it",
	先在左侧选择一个项目: "Select an item on the left first",
	"先在左侧选择一个项目 — 资料库跟随项目。": "Select a project on the left first - the library follows the project.",
	"先在左侧选择一个项目 — 资料库跟随项目文件夹。": "Start by selecting a project on the left - the library follows the project folder.",
	"先提供背景方向，其他区域可继续单独调整。": "Provide the background direction first, and other areas can continue to be adjusted individually.",
	"先用 read_file 读回这份方案（它在当前项目之外，读到它需要你先申请访问批准），对照仓库现状核对需求与步骤，有出入的地方先记下结论；": "First use read_file to read back the plan (it is outside the current project, and reading it requires you to apply for access approval first), check the requirements and steps against the current situation of the warehouse, and write down the conclusions if there are any discrepancies;",
	"先用 read_file 读回这份方案，对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；": "First use read_file to read back the plan, check the requirements and steps against the current situation of the warehouse, and if there are any discrepancies, write down the conclusion and update the plan file;",
	先进入一个项目: "Enter a project first",
	"先进入一个项目，再操作它的记忆": "Enter a project first, then operate its memory",
	先选一个工作目录: "Select a working directory first",
	"克制的中性灰阶。": "Restrained neutral grayscale.",
	"全局上下文。注入顺序：全局 AGENTS.md（优先级 5）→ 项目 AGENTS.md（10）；load_context 的 addition/except 全局叠加到每个工作区。": "Global context. Injection order: global AGENTS.md (priority 5) → project AGENTS.md (10); addition/except of load_context is globally superimposed to each workspace.",
	全局上下文加载: "Global context loading",
	"全局基线适用于所有项目；项目可按同名任务类型覆盖。": "Global baselines apply to all projects; projects can be overridden by task type with the same name.",
	"全局搜索：跨项目查找会话、消息与学习资料。": "Global search: Find conversations, messages, and learning resources across projects.",
	全局约束: "Global instructions",
	"全局规则作为基线；这里只编辑项目覆盖，同名任务类型以项目规则为准。当前合并后 {0} 条。": "Global rules are used as the baseline; only project coverage is edited here, and the task type with the same name is subject to project rules. There are currently {0} items merged.",
	全局记忆: "Global memory",
	"全应用的出口流量走哪里，以及它们信任哪个根证书。": "Where does all application egress traffic go, and which root certificates do they trust.",
	全选: "Select all",
	全部: "All",
	全部删除: "Delete all",
	全部工具: "All tools",
	全部工具可用: "All tools available",
	全部状态: "All status",
	全部类型: "All types",
	全部角色: "All characters",
	公式: "Formula",
	"六位数字码 5 分钟内有效且只能使用一次": "The six-digit code is valid within 5 minutes and can only be used once",
	"共 {0} 个 · 已信任 {1}{2}": "{0} total · {1} trusted{2}",
	"共 {0} 个 · 已启用 {1}": "{0} in total · {1} enabled",
	关于与更新: "About and updates",
	关系: "Relationship",
	关系图: "Relationship diagram",
	关系图例: "Relationship legend",
	关系图加载中: "Relationship diagram loading",
	关联: "Association",
	关闭: "Close",
	关闭并保留草稿: "Close and keep draft",
	"恢复默认？": "Reset to defaults?",
	"将清除已发布的主题与当前草稿，无法撤销。": "This clears the published theme and the current draft. It cannot be undone.",
	"主题文件过大，请检查是否误选了其他文件": "Theme file is too large; check that you picked the right file",
	"关闭 Sub Agent": "Close Sub Agent",
	"关闭 {0} 失败": "Failed to close {0}",
	"关闭了 {0}": "{0} is closed",
	"关闭后工具从工具集移除；启用但 API 地址为空时，调用返回“未配置生图 API”。": "The tool is removed from the tool set after closing; when enabled but the API address is empty, the call returns \"Unconfigured graphing API\".",
	关闭工作流标签: "Close workflow label",
	"关闭提示：{0}": "Close prompt: {0}",
	关闭文本预览: "Turn off text preview",
	关闭网格吸附: "Turn off grid snapping",
	关闭节点目录: "Close node directory",
	"关闭设置？": "Close settings?",
	关闭详情: "Close details",
	关闭详细调整: "Turn off detailed adjustments",
	关闭配对码: "Turn off pairing code",
	关闭面板: "Close panel",
	关闭预览: "Close preview",
	其他: "Other",
	其他处理方式: "Other processing methods",
	"其余时间用另一个模式；跨天时段同样有效。": "Use another mode for the rest of the time; cross-day periods are also valid.",
	兼容: "Compatible",
	"兼容旧版 AI 节点。": "Compatible with older versions of AI nodes.",
	"兼容旧版 Python 脚本节点。": "Compatible with older versions of Python script nodes.",
	"兼容旧版分支节点。": "Compatible with older version branch nodes.",
	"兼容旧版转换节点。": "Compatible with legacy conversion nodes.",
	内存中断自动续跑: "Automatically resume running after memory interruption",
	内容宽度: "Content width",
	"内容（content）": "content",
	内核配置: "Kernel configuration",
	内置: "Built-in",
	内置默认: "Built-in default",
	"内置：": "Built-in:",
	写: "Write",
	"写下想法…": "Write down ideas...",
	"写下注释…": "Write a note...",
	"写点什么，助手下次就会读到它。": "Write something and the assistant will read it next time.",
	"决定工具执行前是否需要你确认。": "Determine whether the tool requires your confirmation before execution.",
	"决定模型是否接收图片，以及是否启用推理参数。": "Determines whether the model receives images and whether inference parameters are enabled.",
	"准备开干！": "Ready to start!",
	几号: "What’s the number?",
	出错: "Error",
	分层: "Layering",
	"分支 {0}": "Branch {0}",
	"分支（兼容）": "Branch (compatible)",
	分段: "Segmentation",
	分组: "Grouping",
	"分组.{0}": "Grouping.{0}",
	分组键: "Grouping key",
	打开项目侧栏: "Open project sidebar",
	收起项目侧栏: "Collapse project sidebar",
	"当前窗口太小，无法分屏": "The window is too small to split",
	切换侧栏: "Toggle sidebar",
	"切换到 ": "Switch to",
	"切换前要如何处理当前草稿？": "How to process the current draft before switching?",
	切换右侧栏: "Toggle right column",
	切换模式: "Switch mode",
	"切换模式，当前 {0}": "Switch mode, currently {0}",
	"列出 {0}": "List {0}",
	列出目录: "List directory",
	列表视图: "List view",
	刚刚: "Just now",
	刚刚打开: "Just opened",
	创建: "Create",
	"创建 {0}": "Create {0}",
	"创建一个模型组来整理所有供应商下的模型。": "Create a model group to organize models under all suppliers.",
	创建中: "Creating",
	"创建中…": "Creating...",
	创建了: "Created",
	创建你的第一个文件夹: "Create your first folder",
	创建分组来整理常用模型: "Create groups to organize commonly used models",
	"创建失败：{0}": "Creation failed: {0}",
	创建定时任务: "Create a scheduled task",
	创建技能: "Create skills",
	创建文件: "Create file",
	创建文件夹: "Create folder",
	"创建文件夹，整理资料库中的方案。": "Create folders to organize plans in the library.",
	创建项目: "Create project",
	删: "Delete",
	删除: "Delete",
	"删除 ": "Delete",
	"删除 Hook？": "Delete Hook?",
	"删除 {0}": "Delete {0}",
	"删除 {0} 行": "Delete row {0}",
	"删除会话及历史？": "Delete session and history?",
	"删除供应商及其模型配置？": "Delete supplier and its model configuration?",
	删除全部队列项和历史: "Delete all queue items and history",
	删除内容: "Delete content",
	"删除子代理 ": "Delete subagent",
	删除容器及其内容: "Delete container and its contents",
	删除已结束历史: "Delete ended history",
	删除待发送内容: "Delete content to be sent",
	"删除技能 {0}": "Delete skill {0}",
	"删除技能及目录？": "Delete skills and directories?",
	删除文件夹: "Delete folder",
	"删除文件夹（含里面全部条目）": "Delete folder (including all entries in it)",
	删除方案: "Delete plan",
	删除标记: "Delete mark",
	"删除模型组（模型保留）？": "Delete model group (model retained)?",
	"删除模型配置？": "Delete model configuration?",
	删除此消息及之后内容: "Delete this message and subsequent content",
	删除此轮及之后内容: "Delete this round and subsequent content",
	删除组: "Delete group",
	"删除角色分配 {0}": "Delete role assignment {0}",
	删除记忆: "Delete memory",
	删除连线: "Delete connection",
	"删除选中元素（{0}）": "Delete selected element ({0})",
	删除项目: "Delete project",
	"删除项目及会话记录？": "Delete project and session records?",
	刷新: "Refresh",
	"刷新中…": "Refreshing...",
	刷新人工任务: "Refresh human tasks",
	刷新成果库: "Refresh the results library",
	刷新激活状态: "Refresh activation status",
	刷新笔记文件树: "Refresh note file tree",
	刷新进程列表: "Refresh process list",
	刷新队列: "Refresh queue",
	前置: "Prefix",
	剪切: "Cut",
	加入队列: "Join queue",
	加粗: "Bold",
	"加载 {0} 失败：{1}": "Failed to load {0}: {1}",
	加载中: "Loading",
	"加载中...": "Loading...",
	"加载中…": "Loading...",
	"加载失败：": "Loading failed:",
	"加载失败：{0}": "Loading failed: {0}",
	加载技能: "Loading skills",
	"加载技能 · {0}": "Loading skills · {0}",
	加载类型: "Loading type",
	助手回复: "Assistant reply",
	勾选后从成果库移除: "Remove from the results library after checking",
	匹配器: "Matcher",
	"匹配这些主机的请求将直连，不经过 HTTP 代理；命令工具按同一份规则写入 NO_PROXY。 多个规则用英文逗号分隔。": "Requests matching these hosts will be connected directly without going through the HTTP proxy; the command tool writes NO_PROXY according to the same rules. Multiple rules are separated by commas.",
	单次: "Single",
	"单次 (single)": "single",
	"单次 · {0}": "Single · {0}",
	单步调试: "Single-step debugging",
	"单步运行中…": "Single stepping...",
	卸载: "Uninstall",
	"卸载插件及目录？": "Uninstall plug-ins and directories?",
	历史: "History",
	"压缩保留最近 Step 数": "Compression retains the most recent Step number",
	压缩后: "After compaction",
	压缩未完成: "Compression not completed",
	原上下文已保留: "The original context has been retained",
	"原上下文已保留 · {0}": "The original context has been retained · {0}",
	原始配置: "Original configuration",
	"原文已变化或暂未加载，无法准确定位。": "The original text has changed or has not been loaded yet, and cannot be accurately located.",
	"原模型「{0}」已不可用，已改用「{1}」": "The original model \"{0}\" is no longer available and has been replaced by \"{1}\"",
	去登录: "Go to login",
	参数: "Parameters",
	双击打开: "Double-click to open",
	双击文本预览: "Double-click text preview",
	"发现新版本 v": "New version v found",
	"发现新版本 v{0}": "New version v{0} found",
	"发现新版本 v{0}，点击下载": "Found new version v{0}, click to download",
	"发现新版本 v{0}，点击打开下载页": "Found new version v{0}, click to open the download page",
	发现新版本时会在顶部显示提示条: "Display a tooltip at the top when a new version is found",
	发送: "Send",
	取消: "Cancel",
	取消下载: "Cancel download",
	取消任务: "Cancel task",
	取消固定右侧栏: "Unpin right sidebar",
	取消固定左侧栏: "Unpin the left column",
	"取消失败：{0}": "Cancellation failed: {0}",
	取消收藏: "Cancel favorites",
	"取消收藏：{0}": "Cancel collection: {0}",
	"取消暴露为 Agent 工具": "Unexpose as Agent tool",
	取消更新: "Cancel update",
	取消置顶: "Unpin",
	"取消运行 {0}": "Cancel running {0}",
	"取消选择 {0}": "Deselect {0}",
	"只属于「{0}」的记忆 — 模型在会话里读它，你在这里整理它。": "Memory belonging only to \"{0}\" — the model reads it in session, you organize it here.",
	"只改变背景板，聊天区、输入栏和控件保持中性。": "Only the background panel is changed, the chat area, input fields and controls remain neutral.",
	可用模式: "Available modes",
	可用至: "Available to",
	"可选。填写 PEM 根证书路径后，模型请求以它为信任根，并以 SSL_CERT_FILE、NODE_EXTRA_CA_CERTS 等变量注入 MCP 与命令工具；留空则使用系统信任链。": "Optional. After filling in the PEM root certificate path, the model requests it as the root of trust, and injects variables such as SSL_CERT_FILE and NODE_EXTRA_CA_CERTS into the MCP and command tools; if left blank, the system trust chain is used.",
	"可选：自然语言格式说明": "Optional: Natural language format description",
	右侧工具: "Tools on the right",
	右侧工具栏: "Right toolbar",
	合并: "Merge",
	"合并多个输入，取首个有效值。": "Combine multiple inputs and take the first valid value.",
	"同一主题在两种模式下保持不同的明暗气质。": "The same theme maintains different light and dark qualities in the two modes.",
	同步项目: "Sync Project",
	名称: "Name",
	名称不能包含路径分隔符: "Name cannot contain path separators",
	"后端进程已停止响应（可能已崩溃）。请重启应用以恢复。": "The backend process has stopped responding (possibly crashed). Please restart the app to recover.",
	"向 Sub Agent 发送消息...": "Send message to Sub Agent...",
	"向 {0} 发送了消息": "Sent message to {0}",
	"向 {0} 发送消息失败": "Failed to send message to {0}",
	向下调整高度: "Adjust height downwards",
	"向供应商 API 发送的模型标识。": "Model ID sent to vendor API.",
	向右调整宽度: "Adjust width right",
	启动时自动检查更新: "Automatically check for updates on startup",
	启用: "Enable",
	"启用 generate_image 工具": "Enable generate_image tool",
	启用了: "Enabled",
	"启用后 generate_image 工具才会上传工具集；未启用时调用会被拦截。": "The generate_image tool will upload the tool set only after it is enabled; when it is not enabled, the call will be intercepted.",
	启用或关闭生图工具: "Enable or disable the drawing tool",
	"启用技能 {0}": "Enable skill {0}",
	启用推理预算: "Enable inference budget",
	"启用插件 {0}": "Enable plugin {0}",
	命中: "hit",
	命令: "Command",
	"命令 ": "Command",
	"命令 {0}": "Command {0}",
	"命令…（curl/git/ffmpeg 等）": "Command... (curl/git/ffmpeg, etc.)",
	命令行: "Command line",
	命令输出: "Command output",
	回到子代理最新: "Return to subagent latest",
	回到最新: "Back to latest",
	回到最新消息: "Back to latest news",
	回到编辑: "Return to editing",
	回滚: "Rollback",
	"固定 revision": "fixed revision",
	固定右侧栏: "Fixed right sidebar",
	固定左侧栏: "Fixed left column",
	图标: "Icon",
	图标色彩: "Icon color",
	图片: "Picture",
	"图片加载失败：{0}": "Image loading failed: {0}",
	"图片暂时取不到，重试": "The picture cannot be retrieved temporarily, try again",
	图谱: "Map",
	"在 LamTools 手机端输入此数字": "Enter this number in LamTools mobile app",
	"在会话里让助手写下记忆，它就会出现在这里。": "Ask the assistant to write a memory in a session and it will appear here.",
	"在当前能力范围内自动批准（工作目录外仍会确认）": "Automatically approve within current capabilities (will still be acknowledged outside the working directory)",
	在线: "Online",
	"在聊天里说出你的想法，助手会一边问一边把方案写进「": "Speak your thoughts in the chat, and the assistant will write the plan into \"",
	在里面新建文件夹: "Create a new folder in it",
	在里面新建记忆: "Create new memory in it",
	处理中: "Processing",
	"处理中…": "Processing...",
	处理器类型: "Processor type",
	处理您的日常任务: "Tackle your daily tasks",
	处理方式: "Processing method",
	备注: "Remarks",
	复位: "Reset",
	复制: "Copy",
	复制代码: "Copy code",
	复制回复: "Copy reply",
	复制失败: "Copy failed",
	"复制失败：当前环境无法访问剪贴板": "Copy failed: Clipboard is not accessible in the current environment",
	"复制完整 ID": "Copy full ID",
	"复制完整会话 ID": "Copy full session ID",
	复制数字码: "Copy numeric code",
	复制消息: "Copy message",
	复制路径: "Copy path",
	外观: "Appearance",
	外观模式: "Appearance mode",
	"外部搜索内核（subprocess / http）": "External search kernel (subprocess/http)",
	多模态: "Multimodality",
	"多模态（支持图片）": "Multimodality (supports images)",
	大纲: "Outline",
	失败: "Failed",
	"如 AGENTS.md / CONTEXT.md": "Such as AGENTS.md / CONTEXT.md",
	"如 gpt-image-1 / flux 等，留空使用服务端默认": "Such as gpt-image-1 / flux, etc., leave it blank to use the server default",
	"如 my-skill（字母/数字/._-）": "such as my-skill (letters/numbers/._-)",
	"如需接入独立搜索工具（如 baidu-serp-api、SearXNG、openserp 等），在原始配置中扩展": "If you need to access independent search tools (such as baidu-serp-api, SearXNG, openserp, etc.), expand in the original configuration",
	"如：我的 DeepSeek": "Such as: My DeepSeek",
	委派子代理: "Delegate subagent",
	"委派子代理：{0}": "Delegating subagent: {0}",
	子代理: "Subagent",
	"子代理 (agent)": "subagent (agent)",
	"子代理 {0}": "Subagent {0}",
	子代理委派策略: "Subagent delegation policy",
	子代理资源统计: "Subagent resource statistics",
	子代理运行中: "Subagent is running",
	"子代理运行中：{0}": "Subagent running: {0}",
	子层: "Sublayer",
	子工作流: "Subworkflow",
	子文档: "Subdocument",
	"字段，例如：": "Field, for example:",
	字节读取完成: "Byte reading completed",
	学习: "Learning",
	"学习、探索、温习": "Learn, explore, review",
	学科: "Subject",
	"安全网关已启动；LAN 使用 Noise 加密，公网连接通过自托管 Relay。": "Security gateway is up; LAN is encrypted using Noise, public network connection is through self-hosted Relay.",
	安全边界: "Security Boundary",
	安装: "Installation",
	"安装中…": "Installing...",
	安装依赖: "Install dependencies",
	安装包约: "Installation package about",
	"安装完成后 Sunday 会自动重新打开。": "Sunday will automatically reopen after installation is complete.",
	安装成功: "Installation successful",
	"安装成功：{0}": "Installation successful: {0}",
	安装插件: "Install plugin",
	"完全编辑、自动批准，并允许访问工作目录外": "Full edit, auto-approve, and allow access outside working directory",
	完全访问: "Full access",
	完全访问已包含: "Full access included",
	"完全访问模式会临时允许访问工作目录之外的路径。": "Full access mode temporarily allows access to paths outside the working directory.",
	完成: "Complete",
	完整归档: "Complete archive",
	"完整归档导出失败：{0}": "Full archive export failed: {0}",
	"完整归档已保存：{0}": "Complete archive saved: {0}",
	"完整归档正在准备中，请稍候。": "The complete archive is being prepared, please wait.",
	"官方发现与 Relay 必须登录": "Official discovery and Relay must be logged in",
	官方模板: "Official template",
	定时任务: "Scheduled tasks",
	"定时任务 › {0}": "Scheduled tasks › {0}",
	"定时任务 › 新建任务": "Scheduled tasks › Create new task",
	"定时任务是一句交给 Agent 的长期指令：到点它会自己开工，跑完把结果留在会话里。 点右上角「创建定时任务」，或直接在聊天里说「每天九点把 XX 做一遍」。": "A scheduled task is a long-term instruction given to the Agent: when the time comes, it will start work by itself, and when it is finished, the results will be left in the session. Click \"Create a scheduled task\" in the upper right corner, or directly say \"Do XX at nine o'clock every day\" in the chat.",
	定时任务模板: "Scheduled task template",
	定时切换: "Scheduled switching",
	实时: "real time",
	字幕暗底: "Dim subtitle background",
	"未能保存字幕暗底。": "Could not save the subtitle background.",
	实时模式设置: "Realtime settings",
	"实时模式下一次模型请求生效，不影响普通聊天。": "Applies to the next model request in realtime mode, not regular chats.",
	留空使用默认行为: "Leave blank to use defaults",
	"无法读取实时模式设置。": "Could not load realtime settings.",
	"无法保存实时模式设置。": "Could not save realtime settings.",
	实时预览: "Live preview",
	实测: "Measured",
	审批: "Approval",
	容器内没有可选元素: "There are no optional elements in the container",
	宽松: "Loose",
	密码: "Password",
	对话: "Dialogue",
	导入: "Import",
	"导入 JSON": "Import JSON",
	"导入失败：{0}": "Import failed: {0}",
	导入工作流: "Import workflow",
	导出: "Export",
	"导出失败（{0}）": "Export failed ({0})",
	"导出失败：{0}": "Export failed: {0}",
	将移除此处的: "Will be removed here",
	"将丢弃：{items}。已完成的工具结果会保留，终止后不能继续。": "Will be discarded: {items}. Completed tool results are kept, and a terminated turn cannot be continued.",
	"尚未启动 Sub Agent": "Sub Agent has not been started yet",
	"尚未生成配对码。": "No pairing code has been generated yet.",
	尚未登录服务器账号: "Not logged in to the server account yet",
	尚未评估: "Not evaluated yet",
	尚未连接: "Not connected yet",
	"尚未配对手机。": "The phone has not been paired yet.",
	尝试: "Try",
	就绪: "Ready",
	局域网: "LAN",
	"局部图超过建议范围（{0} 节点 / {1} 条关系），已保持分页；当前布局在主线程分层计算。": "The partial graph exceeds the recommended range ({0} nodes / {1} relations) and paging has been maintained; the current layout is calculated hierarchically on the main thread.",
	展开: "Expand",
	搜索图层: "Search layers",
	没有匹配的图层: "No matching layers",
	吸附: "Snap",
	辅助线: "Guides",
	父级: "Parent",
	尺寸: "Size",
	宽度: "Width",
	高度: "Height",
	填充: "Fill",
	内容适配: "Fit content",
	固定值: "Fixed",
	未设置: "Unset",
	最小: "Min",
	最大: "Max",
	背景透明度: "Background opacity",
	图片格式无法识别: "Unrecognized image format",
	"SVG 不允许包含脚本": "SVG must not contain scripts",
	"展开 ": "Expand",
	"展开 {0}": "Expand {0}",
	"展开{0}分区": "Expand {0} partition",
	展开全部会话: "Expand all sessions",
	"展开另外 {0} 个会话": "Expand {0} more sessions",
	展开最近会话: "Expand recent conversations",
	展开运行详情: "Expand run details",
	工作业务: "Work business",
	工作区: "Workspace",
	"工作区域保持纯色，颜色只用于控件层级。": "Keep the work area solid, colors are only used at the control level.",
	工作台: "Workbench",
	"工作根目录：": "Working root directory:",
	工作模式列表: "Working mode list",
	工作模式详情: "Working mode details",
	工作流: "Workflow",
	工作流不存在: "Workflow does not exist",
	工作流名称: "Workflow name",
	工作流对话: "Workflow dialog",
	工作流有未保存修改: "Workflow has unsaved modifications",
	工作流检查器: "Workflow Inspector",
	工作流画布: "Workflow canvas",
	工作流画布操作: "Workflow canvas operations",
	工作流缩略图: "Workflow thumbnail",
	工作流节点操作: "Workflow node operations",
	工作流节点目录: "Workflow node directory",
	工作流触发器与激活: "Workflow triggers and activation",
	工作流资源: "Workflow resources",
	工作流运行输入: "Workflow run input",
	工作流连线操作: "Workflow connection operation",
	工作流队列与历史: "Workflow queues and history",
	工作环境: "Work environment",
	"工作环境：{0}": "Working environment: {0}",
	工作目录: "Working directory",
	"工作目录外的读写与命令行访问会先征求你的确认，批准后本次执行。": "Read, write and command line access outside the working directory will ask for your confirmation first and then execute it after approval.",
	工作目录外访问: "Access outside working directory",
	"工作目录外访问设置保存失败，已回滚：{0}": "Failed to save access settings outside the working directory and has been rolled back: {0}",
	工作目录外需确认: "Need to confirm outside the working directory",
	工具: "Tools",
	"工具 {0} 不可用：请求了当前环境没有注册的工具。": "Tool {0} is not available: A tool that is not registered in the current environment was requested.",
	工具不可用: "Tool not available",
	"工具不可用：{0}": "Tool not available: {0}",
	工具列表: "Tool list",
	工具执行前请求批准: "Approval requested before tool execution",
	工具模式: "Tool modes",
	工具调用: "Tool call",
	工具集: "Toolset",
	左对齐: "left aligned",
	已中断: "Interrupted",
	"已从此处创建分叉会话；仅复制对话历史，未复制工作区或运行时状态。": "A forked session has been created from here; only the conversation history is copied, not the workspace or runtime state.",
	已保存: "Saved",
	"已保存，重启后端后生效。": "Saved, it will take effect after restarting the backend.",
	"已保存：{0}": "Saved: {0}",
	"已保留本地修改，正在重试保存…": "Local modifications have been retained, retrying to save...",
	已信任: "Trusted",
	已修改: "Modified",
	已停用: "Disabled",
	"已停用。": "Disabled.",
	已停用触发器: "Trigger disabled",
	已允许: "Allowed",
	已关闭: "Closed",
	已创建任务: "Task created",
	"已创建：{0}": "Created: {0}",
	"已删除此轮及之后的对话；文件与成果保持不变。": "This round and subsequent conversations have been deleted; files and results remain unchanged.",
	"已加入队列：{0}": "Queued: {0}",
	已压缩: "Compressed",
	"已发布 v": "Published v",
	已取消: "Cancelled",
	"已取消完整归档导出。": "Full archive export canceled.",
	已取消暴露: "Exposure canceled",
	已取消队列运行: "Queue run canceled",
	已启用: "Enabled",
	已复制: "Copied",
	"已复制 {0} 个元素": "{0} elements copied",
	"已复制完整会话 ID": "Full session ID copied",
	已失联: "Lost contact",
	已完成: "Completed",
	"已完成|已失败|已中断|已取消": "Completed|Failed|Interrupted|Cancelled",
	"已导入：{0}": "Imported: {0}",
	"已导出工作流 JSON": "Workflow JSON exported",
	"已导出：{0}": "Exported: {0}",
	已就绪: "Ready",
	"已就绪 · 已配置密钥": "Ready · Key configured",
	已开启: "Enabled",
	已截断: "Truncated",
	已打开: "Already open",
	已收藏: "Favorite",
	"已新增触发器，请填写配置后保存。": "A new trigger has been added. Please fill in the configuration and save it.",
	"已是最新版本（v": "Already the latest version (v",
	"内部测试版，已跳过应用内更新检查（请用 update-constant.ps1 更新）": "Internal test build: in-app updates are skipped (use update-constant.ps1 to update).",
	已暂停: "Paused",
	"已暂停（单步）": "Paused (single step)",
	已暴露: "Exposed",
	"已暴露：{0}": "Exposed: {0}",
	"已替换并激活。": "Replaced and activated.",
	已替换并激活触发器: "Trigger replaced and activated",
	已标记: "Flagged",
	"已添加 {0} 个目录": "{0} directories added",
	"已添加节点：{0}": "Node added: {0}",
	"已清理 {0} 个队列/历史项": "{0} queue/history items cleared",
	"已激活。": "Already activated.",
	已激活触发器: "Trigger activated",
	已登录: "Already logged in",
	已禁用: "Disabled",
	已移除: "Removed",
	"已粘贴 {0} 个元素": "{0} elements pasted",
	已获取: "Obtained",
	已设为默认模型: "Already set as default model",
	已评估但未通过: "Evaluated but failed",
	"已读取：{0}": "Read: {0}",
	"已调用{0}个工具…": "{0} tools have been called...",
	已跳过: "Skipped",
	已运行: "Already running",
	已连接: "Connected",
	已退出: "Exited",
	已选: "Selected",
	已选中容器: "Container selected",
	"已通过，掌握{0}": "Passed, mastered {0}",
	已配对移动设备: "Mobile device paired",
	已配对设备: "Device paired",
	"已配置（留空保持原密钥）": "Already configured (leave blank to keep the original key)",
	已采用远端版本: "Remote version has been adopted",
	"已重命名：{0}": "Renamed: {0}",
	已锁定区域: "Region locked",
	布局: "Layout",
	带输入运行: "Run with input",
	常量: "Constant",
	常量值: "Constant value",
	"并发 {0}": "Concurrency {0}",
	并发上限: "Concurrency limit",
	库根: "Kugan",
	应用: "Apply",
	建议: "Suggestion",
	建议模型: "Suggested model",
	"建议模型 {0}": "Suggested model {0}",
	开启: "Enable",
	"开启后生成设备身份和一次性六位数字配对码。": "Generate device identity and one-time six-digit pairing code after turning it on.",
	开启手机控制: "Enable mobile phone control",
	开启网格吸附: "Enable grid snapping",
	开始: "Start",
	开始使用: "Getting started",
	"开始前需要配置一个模型供应商，让 Agent 能思考与回复。": "Before starting, you need to configure a model provider so that the Agent can think and reply.",
	"开始时间（可选）": "Start time (optional)",
	开始配置: "Start configuration",
	开工: "Start work",
	引导: "Boot",
	引擎: "Engine",
	引用: "Reference",
	"引用外部工作流，iterate 控制执行模式": "Reference to external workflow, iterate controls execution mode",
	归到文件夹: "Return to folder",
	归属此账号的设备: "Devices belonging to this account",
	"当主模型为文本模型且需要理解图片/视频等附件时，能力提示词会引导主 Agent 用此模型委派 sub_agent 查看。仅显示已声明": "When the main model is a text model and attachments such as pictures/videos need to be understood, the ability prompt word will guide the main Agent to use this model to delegate sub_agent to view it. Show only declared",
	当前主题: "Current topic",
	当前会话: "Current session",
	当前会话可临时切换: "The current session can be temporarily switched",
	当前会话说明: "Current session description",
	"当前使用内置默认：{0}": "Currently using built-in default: {0}",
	当前供应商: "Current supplier",
	"当前全局基线：{0}": "Current global baseline: {0}",
	当前六位数字配对码: "Current six-digit pairing code",
	当前六位配对码: "Current six-digit pairing code",
	"当前内核：{0}": "Current core: {0}",
	当前显示: "Currently displayed",
	"当前未配置 Relay，手机无法仅凭数字码发现这台电脑；请先配置远程中转服务。": "Relay is not currently configured, and the mobile phone cannot discover this computer based on the digital code alone; please configure the remote relay service first.",
	"当前来源：全局配置": "Current source: global configuration",
	"当前来源：内置默认（未配置全局 guide）": "Current source: built-in default (global guide not configured)",
	"当前来源：继承全局 / 内置默认（未配置项目级 guide）": "Current source: inherited global/built-in default (no project-level guide configured)",
	"当前来源：项目配置": "Current Source: Project Configuration",
	当前桌面工作环境: "Current desktop working environment",
	当前模型组: "Current model group",
	当前模式: "Current mode",
	当前模式由插件提供: "The current mode is provided by a plugin",
	"当前步骤：第 {0} 步，{1}，{2}": "Current step: step {0}, {1}, {2}",
	"当前没有 checklist": "There is currently no checklist",
	当前没有可分叉的会话: "There are currently no forkable sessions",
	当前没有可回退的会话: "There are currently no sessions to roll back",
	"当前没有可用的项目，无法打开文件": "There are currently no projects available and the file cannot be opened.",
	当前没有可编辑的会话: "There are currently no editable sessions",
	当前没有排队运行: "There are currently no queued runs",
	"当前没有项目覆盖，沿用全局基线；同名任务类型新增项目规则后将由项目覆盖。当前生效 {0} 条。": "There is currently no project coverage, and the global baseline will be used; after a new project rule is added to the task type with the same name, it will be covered by the project. {0} items are currently in effect.",
	当前版本: "Current version",
	"当前版本与软件更新（优先读取官网更新清单，官网不可达时回退 GitHub Releases）。": "Current version and software updates (priority is given to reading the official website update list, and falling back to GitHub Releases when the official website is unreachable).",
	"当前环境不支持拖拽安装（请使用 Release URL 粘贴安装）": "The current environment does not support drag-and-drop installation (please use Release URL to paste and install)",
	当前环境不支持文件导出: "File export is not supported in the current environment",
	当前环境不支持文件选择: "File selection is not supported in the current environment",
	当前环境不支持附件选择: "Attachment selection is not supported in the current environment",
	"当前笔记没有保存处理，修改仍保留。": "The current note has not been saved and the modifications are still retained.",
	当前组: "Current group",
	"当前继承全局有效策略：{0}": "Currently inheriting the global effective policy: {0}",
	当前计划: "Current plan",
	当前账号: "Current account",
	"当前选择：{0}": "Current selection: {0}",
	当前配对码: "Current pairing code",
	当前队列: "Current queue",
	当前项目: "Current project",
	"当前项目没有本地覆盖。": "The current project has no local overrides.",
	"当前项目覆盖：{0}": "Current project coverage: {0}",
	"当前项目还没有可用会话。新建会话后即可开始工作。": "There are no sessions available for the current project. Create a new session and start working.",
	当前默认状态: "Current default state",
	待你选择: "Waiting for your choice",
	待处理: "Pending",
	待处理项: "Pending items",
	待定: "Pending",
	待审核: "Pending review",
	待接入: "Waiting for access",
	待评定: "Pending evaluation",
	待配置: "To be configured",
	"待配置 · 缺少 API Key": "To be configured · Missing API Key",
	循环: "Loop",
	"循环 (loop)": "loop",
	必填: "required",
	"必须与所选供应商的 API 基础 URL 一致。": "Must match the selected vendor's API base URL.",
	快捷操作: "Quick operation",
	快速开始: "Quick start",
	思索: "Thinking",
	思考: "Thinking",
	"思考中…": "Thinking...",
	"思考了{0}s": "Thought {0}s",
	思考了一会: "Thinking for a while",
	思考模式: "Thinking model",
	思考等级: "Thinking level",
	思考等级选项: "Think about level options",
	恢复: "Recovery",
	"恢复 {0}": "Restore {0}",
	恢复到成果库: "Restore to results library",
	恢复默认: "Restore default",
	"想了解什么？": "What do you want to know?",
	"想如何整理笔记…": "How to organize notes...",
	"想学什么…": "What do you want to learn...",
	成员: "Member",
	成果: "Results",
	成果列表: "Results list",
	成果库: "Results library",
	成果筛选: "Results filtering",
	"我想学{0}，给我讲一下": "I want to learn {0}, tell me about it",
	"或粘贴 GitHub Release URL：": "Or paste the GitHub Release URL:",
	截止: "Deadline",
	"所选目录在工作区之外，已保留绝对路径": "The selected directory is outside the workspace and the absolute path has been reserved",
	手动: "Manual",
	手动触发无需排程: "Manual triggering without scheduling",
	手动运行: "Run manually",
	"手机做方案，电脑开工：方案先存在手机上，桌面端导入后即可核对并开始执行。 自动送达（账号直传）尚未接入，先用导出／导入这一步。": "Make the plan on the mobile phone and start the work on the computer: The plan is first stored on the mobile phone, and can be checked and executed after being imported on the desktop. Automatic delivery (account direct transfer) has not been connected yet, please use the export/import step first.",
	手机控制: "Mobile",
	"手机控制命令将在桌面 Tauri 运行时启用": "Mobile control commands will be enabled when desktop Tauri is running",
	"手机控制命令将在桌面 Tauri 运行时启用。": "Phone control commands will be enabled when desktop Tauri is running.",
	手机控制未能启动: "Mobile phone control failed to start",
	"手机提交数字码后，Relay 只解析连接元数据；真正的配对认证和会话数据仍通过 Noise 加密隧道完成。": "After the mobile phone submits the digital code, Relay only parses the connection metadata; the actual pairing authentication and session data are still completed through the Noise encrypted tunnel.",
	"手机端还没有接入记忆目录：在会话里让助手用记忆工具整理，或连上桌面端在这里浏览。": "The mobile phone has not yet connected to the memory directory: ask the assistant to use the memory tool to organize it in the session, or connect to the desktop to browse here.",
	手机配对: "Mobile phone pairing",
	打开: "Open",
	"打开 ": "Open",
	"打开 {0}": "Open {0}",
	"打开 {0} 的项目记忆": "Open project memory for {0}",
	"打开「{0}」失败：{1}": "Failed to open \"{0}\": {1}",
	"打开会话 {0}": "Open session {0}",
	打开右侧面板: "Open the right panel",
	"打开后阻止系统进入空闲休眠（手动睡眠、合盖休眠不受影响），长任务不会被中断。": "After opening, it prevents the system from entering idle sleep (manual sleep and closed sleep are not affected), and long tasks will not be interrupted.",
	"打开后，模型的提问卡超过 5 分钟无人回答，会按「用户跳过」回传，本轮继续往下走。 需要你授权的审批卡不受影响，会一直等你处理。": "After opening, if no one answers the model's question card for more than 5 minutes, \"User Skip\" will be returned and the current round will continue. Approval cards that require your authorization will not be affected and will be waiting for you to process.",
	"打开完整设置（账号与设备）": "Open full settings (account and device)",
	打开工作区: "Open workspace",
	打开左侧会话栏: "Open the left conversation bar",
	"打开快捷操作，当前模式 {0}": "Open shortcut operation, current mode {0}",
	打开文件夹: "Open folder",
	"打开文件夹 {0}": "Open folder {0}",
	打开的工作流: "Open workflow",
	"打开笔记 {0}": "Open note {0}",
	打开视窗: "Open window",
	打开账号与设备: "Open accounts and devices",
	打开附件失败: "Failed to open attachment",
	"打开附件选择器失败：{0}": "Failed to open attachment selector: {0}",
	"打开项目 {0}": "Open project {0}",
	执行: "Execute",
	"执行 Python 脚本，并通过端口传递变量。": "Execute a Python script and pass variables through the port.",
	执行中: "Executing",
	执行前显示给用户的状态文字: "Status text displayed to the user before execution",
	"执行动作？": "Perform action?",
	执行步骤: "Execute steps",
	"执行进度：{0}": "Execution progress: {0}",
	扩展: "Extension",
	扩展提示: "Extension prompt",
	"扩展自身的审批等级与 hard block 由各自的管理入口负责。": "The approval level and hard block of the extension itself are handled by the respective management portal.",
	"扫描中…": "Scanning...",
	扫描目录: "Scan directory",
	批准: "Approved",
	技能: "Skills",
	"技能加载后 Agent 应遵循的完整指引……": "The complete guidelines that the Agent should follow after the skill is loaded...",
	把这份方案交给当前会话执行: "Hand over this plan to the current session for execution",
	折叠: "Collapse",
	"折叠 {0}": "Collapse {0}",
	"折叠{0}分区": "Collapse {0} partition",
	折叠最近会话: "Collapse recent conversations",
	拍摄一张新照片: "Take a new photo",
	拒绝: "Deny",
	"拖动 {0} 模块排序": "Drag {0} module to sort",
	拖动排序: "Drag to sort",
	拖动调整宽度: "Drag to adjust width",
	拖动调整宽高: "Drag to adjust width and height",
	拖动调整高度: "Drag to adjust height",
	"拖拽 .zip 文件到此处安装": "Drag and drop the .zip file here to install",
	拖拽到这里上传: "Drag and drop here to upload",
	指令: "Command",
	"指令…": "Command...",
	指标: "Indicators",
	按供应商: "By supplier",
	按供应商分类的模型: "Models by Supplier",
	"按修改时间（新到旧）": "By modification time (newest to oldest)",
	按名称: "By name",
	"按工作流 input_params 传入": "Pass in input_params according to workflow",
	"按条件选择后续分支。": "Select subsequent branches conditionally.",
	按清单使用工具: "Use tools from list",
	按状态筛选: "Filter by status",
	按类型筛选: "Filter by type",
	按组: "By group",
	按组分类的模型: "Models by group",
	"按组新增模型时必须填写 API 基础 URL": "When adding a new model by group, the API base URL must be filled in",
	按角色筛选: "Filter by role",
	"按计划运行任务，或在需要时随时执行。": "Run the task on a schedule, or execute it anytime when needed.",
	"换个关键词再试。": "Change the keyword and try again.",
	换个关键词试试: "Try changing the keywords",
	排队: "Queuing",
	消息发送: "Message sending",
	直接引导: "Guide directly",
	"Enter 发送方式": "Enter key behavior",
	"打开时直接按 Enter 会把消息立即交给当前回合；关闭时直接按 Enter 先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种。会话空闲时两个键都开新回合，两个键都不会改动已排队的项。": "When on, pressing Enter hands the message to the current turn immediately; when off, Enter puts it in the input queue and it is sent in order after the current turn ends. Ctrl+Enter always does the other one. When the session is idle both keys start a new turn, and neither key touches items already queued.",
	"Enter 直接引导": "Enter guides directly",
	"当前：Enter 直接引导，Ctrl+Enter 排队": "Now: Enter guides directly, Ctrl+Enter queues",
	"当前：Enter 排队，Ctrl+Enter 直接引导": "Now: Enter queues, Ctrl+Enter guides directly",
	"会话正在运行时发送消息的去向：直接引导会把消息立即交给当前回合；排队会先进入输入队列，本轮结束后按顺序发出。Ctrl+Enter 永远执行另一种，且两个键都不会改动已排队的项。": "Where a message goes while a session is running: Guide directly hands it to the current turn immediately; Queue holds it in the input queue and sends it in order after the current turn ends. Ctrl+Enter always does the other one, and neither key touches items already queued.",
	"排队项，可拖拽调整顺序": "Queued item, drag to reorder",
	拖拽调整顺序: "Drag to reorder",
	"排队失败：{0}": "Queuing failed: {0}",
	"排除的默认上下文文件（except）": "Excluded default context file (except)",
	接口类型: "Interface type",
	无匹配结果: "No matching results",
	部署名称: "Deployment name",
	填写服务商控制台中的部署名称: "Enter the deployment name from your provider console",
	需填写接口地址: "Custom endpoint required",
	请将接口地址中的占位符替换为实际值: "Replace the placeholders in the API address with your actual values",
	请填写部署名称: "Enter the deployment name",
	接口类型与适配参数: "Interface type and adaptation parameters",
	"接收 {0} 消息失败": "Failed to receive {0} message",
	"接收工作流输入。": "Receive workflow input.",
	控件: "Control",
	控制: "Control",
	"控制文件操作的默认范围；更高风险的规则仍由 Sunday 强制执行。": "Default scope for controlling file operations; higher risk rules are still enforced by Sunday.",
	"控制新会话的默认权限；当前任务可以在输入框中临时调整。": "Controls the default permissions for new sessions; the current task can be temporarily adjusted in the input box.",
	"控制模型能看到哪些工具，以及工具在思索 / 执行模式下的暴露方式。": "Control which tools are visible to the model and how the tools are exposed in think/execution mode.",
	"控制过程行前的常规、运行与完成图标；等待和错误仍使用状态色。": "Control the normal, run and complete icons in front of process lines; wait and error still use status colors.",
	推理: "Reasoning",
	推理预算: "Inference budget",
	"描述（description）": "description",
	提交: "Submit",
	"提交中…": "Submitting...",
	"提交数据必须是 JSON 对象": "Submitted data must be a JSON object",
	"提交数据必须是有效 JSON": "Submitted data must be valid JSON",
	"提交数据（JSON）": "Submit data (JSON)",
	提示文本: "Prompt text",
	提示文本不能为空: "Prompt text cannot be empty",
	提问: "Ask a question",
	提问自动继续: "Question continues automatically",
	插件: "Plugins",
	"插件 = 工具 / 技能 / Hooks / MCP 的统一安装单元。内置插件可禁用、不可卸载；每个插件按平台分类（通用 / 桌面端专用 / 移动端专用），本机只列出适用的部分。": "Plug-in = unified installation unit of Tools/Skills/Hooks/MCP. Built-in plug-ins can be disabled and cannot be uninstalled; each plug-in is classified by platform (universal/desktop-specific/mobile-specific), and only the applicable parts are listed here.",
	"插件与 MCP": "Plugins and MCP",
	"插件与 MCP 的 hard block 不能从此页解除。": "The hard block of plug-ins and MCP cannot be released from this page.",
	更多插件: "More plugins",
	在分屏中打开: "Open in split view",
	在右侧分屏中打开: "Open in the right split",
	在下方分屏中打开: "Open in the bottom split",
	插件分区: "Plug-in partition",
	插件功能不可用: "Plug-in function is not available",
	插件未返回有效数据: "The plug-in did not return valid data",
	"插件目录或 .zip 路径": "Plugin directory or .zip path",
	"插值）": "Interpolation)",
	"插入 Callout": "Insert Callout",
	"插入 Mermaid 图": "Insert Mermaid Diagram",
	插入代码块: "Insert code block",
	插入公式: "Insert formula",
	插入引用: "Insert reference",
	插入表格: "Insert table",
	搜索: "Search",
	"搜索 {0}": "Search {0}",
	"搜索不可用：{0}": "Search not available: {0}",
	"搜索中…": "Searching...",
	"搜索了{0}次": "Searched {0} times",
	"搜索了{0}次…": "Searched {0} times...",
	"搜索任务、插件或文件": "Search for tasks, plugins or files",
	搜索供应商: "Search for suppliers",
	搜索内容: "Search content",
	"搜索名称、分类或说明": "Search name, category or description",
	"搜索名称、路径或来源…": "Search name, path or source...",
	搜索工作区索引: "Search workspace index",
	搜索工具: "Search tool",
	搜索成果库: "Search results library",
	"搜索插件未启用。到「插件」页启用 websearch 后可用。": "Search plugin is not enabled. It is available after enabling websearch on the \"Plugins\" page.",
	搜索服务响应正常: "Search service responds normally",
	搜索模型: "Search model",
	搜索模型组: "Search model group",
	搜索模式: "Search mode",
	搜索结果: "Search results",
	搜索节点: "Search node",
	搜索范围: "Search scope",
	搜索记忆: "Search memory",
	搜索资料库: "Search library",
	搜索项目: "Search items",
	搜索项目和会话: "Search projects and sessions",
	撤回: "Withdraw",
	撤销: "Undo",
	撤销后设备立即失去访问权限: "Device immediately loses access after revoking",
	"撤销（Ctrl/Cmd+Z）": "Undo (Ctrl/Cmd+Z)",
	操作: "Operation",
	操作失败: "Operation failed",
	"操作失败：{0}": "Operation failed: {0}",
	支持推理: "Support inference",
	"支持注释（JSONC），保存后即时生效。": "Supports comments (JSONC), which will take effect immediately after saving.",
	"收到了 {0} 的消息": "Message received from {0}",
	收藏: "Collection",
	"收藏：{0}": "Collection: {0}",
	收起: "Collapse",
	"收起 ": "Collapse",
	"收起 {0}": "Collapse {0}",
	收起会话: "Collapse session",
	收起计划: "Collapse plan",
	收起运行详情: "Collapse run details",
	放大对话: "Zoom in on a conversation",
	放弃: "Give up",
	放弃修改: "Abandon modification",
	"放弃未保存的修改？": "Discard unsaved changes?",
	放弃本地修改并采用远端版本: "Abandon local modifications and adopt remote version",
	"敏感路径（如 .env、SSH 凭据）写入和编辑仍会阻断。": "Writing and editing of sensitive paths (e.g. .env, SSH credentials) still blocks.",
	教学示意图: "Teaching diagram",
	教学配图: "Teaching pictures",
	数据: "Data",
	整理: "Organize",
	记忆位置: "Memory locations",
	按项目浏览方案: "Browse plans by project",
	方案操作: "Plan actions",
	资料库分类: "Library categories",
	知识: "Knowledge",
	项目资料: "Project materials",
	文件: "File",
	"文件 {0}": "File {0}",
	"文件 · ": "File ·",
	文件名: "File name",
	"文件名（如 TEAM_RULES.md）": "File name (such as TEAM_RULES.md)",
	文件夹: "Folder",
	文件夹名: "Folder name",
	文件夹名称: "Folder name",
	文件改动: "File changes",
	"文件结束 · ": "End of file ·",
	文件缺失: "File missing",
	文件边界: "File boundaries",
	文本: "Text",
	文本操作: "Text actions",
	文本记录: "Text record",
	文本颜色: "Text color",
	"文本（不支持图片）": "Text (images not supported)",
	文档: "Documentation",
	文档大纲: "Document Outline",
	文档知识: "Documentation knowledge",
	斜体: "italic",
	新任务: "New task",
	新会话将从这里开始: "New session will start here",
	新会话默认: "New session default",
	"新供应商需要填写名称和 API Key": "New supplier needs to fill in name and API Key",
	新增: "New",
	"新增 Hook": "Add new Hook",
	"新增 {0} 行": "Added {0} rows",
	"新增一个模式后，就可以设置它能使用的工具。": "After adding a new mode, you can set the tools it can use.",
	新增供应商: "Add new supplier",
	新增模型: "Add new model",
	新增模式: "New mode",
	新增第一条角色分配: "Add the first role assignment",
	新增触发器: "Add new trigger",
	新建: "New",
	新建任务: "Create new task",
	新建会话: "New conversation",
	新建定时任务: "Create a new scheduled task",
	新建工作流: "Create new workflow",
	新建技能: "Create new skill",
	新建文件夹: "Create new folder",
	"新建文件夹…": "Create new folder...",
	新建方案: "Create new scheme",
	新建模型组: "Create a new model group",
	新建节点: "Create new node",
	新建记忆: "Create new memory",
	新建项目: "New project",
	方案: "Plans",
	方案传输: "Scheme transfer",
	方案名称: "Scheme name",
	"方案就绪后才能开工 — 在聊天里对助手说\"可以开工了\"，它会更新方案状态": "The plan can't be started until the plan is ready - Say \"It's ready to start\" to the assistant in chat and it will update the plan status",
	方案编辑: "Scheme editing",
	方案阅读: "Scheme Reading",
	无依赖: "No dependencies",
	无多模态模型: "No multimodal model",
	无工具: "No tool",
	无序列表: "Unordered list",
	无技能: "No skills",
	"无法创建模型组 {0}": "Unable to create model group {0}",
	"无法打开学习会话，请重试": "Unable to open learning session, please try again",
	"无法打开：{0}": "Unable to open: {0}",
	无法显示: "Unable to display",
	"无法更新连线：端口类型不兼容或端口不存在": "Unable to update connection: port type is incompatible or port does not exist",
	"无法读取文本：{0}": "Unable to read text: {0}",
	"无法连接服务器：{0}": "Unable to connect to server: {0}",
	"无法连接：端口类型不兼容或端口不存在": "Unable to connect: Incompatible port type or port does not exist",
	无钩子: "No hook",
	无需压缩: "No compression required",
	日: "Day",
	日出渐变: "Sunrise gradient",
	日历: "Calendar",
	日历触发器需要时间: "Calendar trigger takes time",
	日历频率: "Calendar frequency",
	日志: "Log",
	日期: "Date",
	时区: "Time zone",
	时间: "Time",
	"时间 {0}": "Time {0}",
	映射: "Mapping",
	"显式替换现有激活，并固定到当前 revision": "Explicitly replace existing activation and pin to current revision",
	显示名称: "Display name",
	显示已移除: "Display removed",
	显示更早的过程: "Show older processes",
	显示模块: "Display module",
	晨会摘要: "Morning meeting summary",
	晨宵: "Morning and evening",
	智能: "Intelligence",
	智能体: "Agent",
	"智能体目标…": "Agent target...",
	"暂不可用：{0}": "Temporarily unavailable: {0}",
	暂停: "Pause",
	"暂停工作流，等待人工批准或拒绝。": "Workflow paused pending manual approval or rejection.",
	暂无: "None yet",
	暂无上下文: "No context yet",
	暂无上下文统计: "No contextual statistics yet",
	暂无会话: "No session yet",
	"暂无内容，创建一个开始。": "No content yet, create one to start.",
	"暂无可显示的 Sub Agent 事件。": "There are no Sub Agent events to display.",
	暂无可添加的模型: "There are no models to add yet.",
	暂无可用工具: "No tools available yet",
	暂无可用数据: "No data available yet",
	暂无可用模型: "No model available yet",
	"暂无可用模型，可手动输入模型 ID": "No model available yet, you can enter the model ID manually",
	暂无已登记项目: "No registered projects yet",
	"暂无已登记项目。": "There are no registered projects yet.",
	"暂无已移除的成果。": "No results have been removed yet.",
	暂无待处理任务: "No pending tasks yet",
	"暂无消息，发送一个任务。": "No message yet, send a task.",
	"暂无笔记关系。": "There is no note relationship yet.",
	"暂无符合筛选条件的成果。": "There are currently no results that meet the filter criteria.",
	暂无节点: "No node yet",
	"暂无触发器。新增后可配置手动或定时入口。": "No trigger yet. After adding, manual or scheduled entrance can be configured.",
	"暂无资源统计。": "No resource statistics yet.",
	"暴露为 Agent 工具": "Exposed as Agent tool",
	更新: "Update",
	"更新 v{0} 已下载并校验，点击安装": "Update v{0} has been downloaded and verified, click to install",
	更新于: "Updated on",
	更新任务清单: "Update task list",
	更新定时任务失败: "Failed to update scheduled task",
	"更新模型标识、能力和运行参数。": "Update model identification, capabilities and operating parameters.",
	更新计划: "Update plan",
	"更新连接信息，已有密钥不会被覆盖。": "Update connection information, existing keys will not be overwritten.",
	替换并激活: "Replace and activate",
	最低思考强度: "Minimum thinking intensity",
	"最低思考强度 {0}": "Minimum thinking intensity {0}",
	最后一个: "Last",
	最多运行次数: "Maximum number of runs",
	最大化: "Maximize",
	最大并发: "Maximum concurrency",
	最大输出: "Maximum output",
	最大运行次数: "Maximum number of runs",
	"最大运行次数（可选）": "Maximum number of runs (optional)",
	最大迭代: "Maximum iterations",
	最小化: "Minimize",
	"最小间隔（秒）": "Minimum interval (seconds)",
	最新版本: "latest version",
	最近: "Recent",
	"最近一次 {0}": "Most recent {0}",
	最近任务: "Recent tasks",
	最近打开: "Recently opened",
	最近项目: "Recent projects",
	最高思考强度: "Highest thinking intensity",
	"最高思考强度 {0}": "Highest thinking intensity {0}",
	有序列表: "Ordered list",
	有效期至: "Valid until",
	有新版本可用: "A new version is available",
	有未保存修改: "There are unsaved modifications",
	有未保存的修改: "There are unsaved changes",
	服务器: "Server",
	"服务器地址必须使用 HTTP 或 HTTPS": "Server address must use HTTP or HTTPS",
	服务器地址格式无效: "Invalid server address format",
	"服务器未返回有效的桌面 Node": "Server did not return a valid desktop Node",
	"服务器请求失败（{0}）": "Server request failed ({0})",
	服务器账号: "Server account",
	服务器返回了无效的登录凭据: "The server returned invalid login credentials",
	服务地址: "Service address",
	未上报: "Not reported",
	未上报缓存: "Cache not reported",
	未保存: "Not saved",
	未关联供应商: "Supplier not associated",
	未分组: "Not grouped",
	"未发现任何 Hook。点击「新增 Hook」创建事件钩子，或切换到「原始配置」手写 JSON。": "No Hook found. Click \"Add Hook\" to create an event hook, or switch to \"Original Configuration\" to write JSON by hand.",
	"未发现任何 Skill。点击「新建技能」创建，或将 SKILL.md 放入技能目录（桌面端为": "No Skill found. Click \"New Skill\" to create, or put SKILL.md into the skill directory (for desktop",
	未发现新目录: "No new directory found",
	未启用: "Not enabled",
	未命中: "Missed",
	未命名定时任务: "Unnamed scheduled task",
	未命名工作流: "Unnamed workflow",
	未命名来源: "Unnamed source",
	未命名节点: "Unnamed node",
	未命名运行: "Unnamed run",
	未命名项目: "Unnamed item",
	"未安装 RAG 插件；可尝试兼容搜索": "RAG plug-in not installed; try compatibility search",
	未找到匹配的项目或会话: "No matching project or session found",
	"未找到对应笔记，无法导航。": "The corresponding note was not found and cannot be navigated.",
	"未找到该消息（可能已被删除或属于子会话）": "The message was not found (may have been deleted or belongs to a subsession)",
	"未找到：{0}": "Not found: {0}",
	未指定: "Not specified",
	未提供命令: "No command provided",
	"未提取到正文摘要。": "The text summary was not extracted.",
	未检查: "Not checked",
	未激活: "Not activated",
	未登录: "Not logged in",
	未知: "Unknown",
	未知命令: "Unknown command",
	未知触发方式: "Unknown trigger method",
	未获取: "Not obtained",
	"未获得收益 · ": "No benefit received ·",
	"未记录任务内容。": "Task content not recorded.",
	未设置事件: "Event not set",
	未设置时间: "Time not set",
	"未设置（可在设置中调整）": "Not set (can be adjusted in settings)",
	未运行: "Not running",
	未连接到搜索服务: "Not connected to search service",
	未选择: "Not selected",
	未配置: "Not configured",
	"未配置（使用内置兜底：{0}）": "Not configured (using built-in cover: {0})",
	"未回答的子代理提问 {count} 个": "{count} unanswered sub-agent question(s)",
	未完成的步骤: "the unfinished step",
	"本地 zip 路径": "Local zip path",
	本地目录: "Local directory",
	本机: "Native",
	"本机命令工具使用的 shell": "Shell used by native command tools",
	本机身份: "Native identity",
	本轮产出: "Output of this round",
	"机器内存不足导致本轮中断时，Sunday 会说明原因，并写明「可用内存大于多少就自动继续」； 内存回来后在同一会话自动开新一轮接着做，最多连续 3 次。你自己先发了新消息时不再自动继续。": "When the current round is interrupted due to insufficient machine memory, Sunday will explain the reason and state \"Automatically continue when the available memory is greater than the available memory\"; after the memory is restored, a new round will be automatically opened in the same session and continued, up to 3 times in a row. It will no longer automatically continue when you send a new message first.",
	权限: "Permissions",
	"权限偏好保存失败：{0}": "Failed to save permission preferences: {0}",
	权限审批: "Permission approval",
	"权限审批与输入框保持一致；工具清单由“工具模式”管理。": "Permission approval is consistent with the input box; the tool list is managed by \"Tool Mode\".",
	权限审批选项: "Permission approval options",
	"权限模式保存失败，已回滚：{0}": "Permission mode save failed, rolled back: {0}",
	条件: "Condition",
	条关系: "relationship",
	条用户指令: "User command",
	来源: "Source",
	来自子代理: "From subagent",
	松开以安装: "Release to install",
	松开鼠标上传附件: "Release the mouse to upload attachments",
	极光渐变: "Aurora gradient",
	极高: "Maximum",
	构建稳定的工作流程: "Build a stable workflow",
	查看: "View",
	"查看 git 差异": "View git diffs",
	"查看 git 状态": "View git status",
	查看全文: "View full text",
	"查看其余 ": "View the rest",
	"查看其余 {0} 步": "View remaining {0} steps",
	查看发布说明: "View release notes",
	查看官方文档: "View official documentation",
	标准: "Standard",
	标准输出: "standard output",
	标记: "Mark",
	标题: "Title",
	"标题（name）": "title (name)",
	框架: "Frame",
	"框架.{0}": "Frame.{0}",
	桌面端专用: "Desktop only",
	"档位 全局档": "gear global file",
	"档位 项目档": "File project file",
	"检查中…": "Checking...",
	"检查失败：": "Check failed:",
	检查更新: "Check for updates",
	"检查最近 24 小时的代码与数据变更，识别运行错误、数据丢失与权限越界等风险，并附代码位置与修复建议。": "Check the code and data changes in the last 24 hours, identify risks such as running errors, data loss, and permission violation, and attach code locations and repair suggestions.",
	检查连接: "Check connection",
	"检测到版本冲突，但无法读取远端版本：{0}": "Version conflict detected, but remote version cannot be read: {0}",
	"检测到版本冲突，远端版本暂不可读取": "Version conflict detected, the remote version is temporarily unreadable",
	森林渐变: "Forest gradient",
	棱镜渐变: "Prismatic Gradient",
	模型: "Model",
	"模型 ID": "Model ID",
	"模型、MCP、命令工具、网页抓取与搜索、插件安装、软件更新下载的出口流量都将经此代理； 应用界面内的网页（渲染层）跟随系统代理设置。留空时这些流量直连，不读取系统环境变量。 本机地址（localhost、127.0.0.1、::1）始终直连。": "The export traffic of models, MCP, command tools, web crawling and searching, plug-in installation, and software update downloads will all go through this proxy; the web pages (rendering layer) in the application interface follow the system proxy settings. When left blank, these flows are connected directly and system environment variables are not read. The local address (localhost, 127.0.0.1, ::1) is always directly connected.",
	模型与供应商: "Models",
	"模型与供应商、外观主题、工具权限等应用配置。": "Configure models, appearance, tool permissions, and other app settings.",
	模型与思考参数: "Models and Thinking Parameters",
	"模型与思考强度：{0} {1}": "Model and thinking intensity: {0} {1}",
	模型分类方式: "Model classification method",
	"模型分类方式保存失败，已回滚：{0}": "The model classification method failed to save and has been rolled back: {0}",
	"模型列表加载失败，可手动输入": "The model list failed to load, you can enter it manually",
	"模型可同时存在于多个组；删除组不会删除模型。": "Models can exist in multiple groups at the same time; deleting a group does not delete the model.",
	模型已创建并加入分组: "The model has been created and added to the group",
	模型已删除: "Model deleted",
	模型已更新: "Model updated",
	模型已添加: "Model added",
	"模型指令…": "Model command...",
	模型数量: "Number of models",
	模型组: "Model group",
	模型组列表: "Model group list",
	模型组已创建: "Model group created",
	模型组已删除: "Model group deleted",
	模型组已更新: "Model group updated",
	模型组成员: "Model group members",
	模型组成员已更新: "Model group members updated",
	模型组空状态: "Model group empty status",
	模型组详情: "Model group details",
	模型能力: "Model capabilities",
	模型选项: "Model options",
	模型配置: "Model configuration",
	模式: "Mode",
	模式名: "Schema name",
	"模式名不能为空，已取消保存": "Schema name cannot be empty, saving canceled",
	"模式名重复：{0}，已取消保存": "Duplicate schema name: {0}, saving canceled",
	模式说明: "Mode Description",
	模板: "Template",
	模板入口: "Template entry",
	横向分布: "Horizontal distribution",
	横向滚动表格: "Horizontal scrolling table",
	橙色: "Orange",
	次: "times",
	次数: "times",
	"次调用 ·": "calls ·",
	"欢迎使用 Sunday": "Welcome to Sunday",
	正在: "Currently",
	"正在下载 v{0}…": "Downloading v{0}...",
	"正在下载…": "Downloading...",
	正在下载更新: "Downloading updates",
	"正在保存…": "Saving...",
	"正在保存项目更改…": "Saving project changes...",
	"正在停止…": "Stopping...",
	"正在准备完整归档，请稍候…": "Preparing complete archive, please wait...",
	"正在创建…": "Creating...",
	正在刷新进程列表: "Refreshing process list",
	"正在加载…": "Loading...",
	正在加载历史消息: "Loading historical messages",
	"正在加载工具模式…": "Loading tool mode...",
	"正在加载成果库…": "Loading results library...",
	正在加载更早消息: "Loading older messages",
	"正在加载笔记…": "Loading notes...",
	正在压缩上下文: "Compressing context",
	正在同步: "Synchronizing",
	"正在回答…": "Answering...",
	正在处理: "Processing",
	"正在安装…": "Installing...",
	正在安装更新: "Installing updates",
	"正在打开…": "Opening...",
	"正在检查…": "Checking...",
	"正在生成配对码…": "Generating pairing code...",
	"正在读取 Sub Agent 记录...": "Reading Sub Agent records...",
	"正在读取…": "Reading...",
	"正在读取后台进程…": "Reading background process...",
	"正在读取定时任务…": "Reading scheduled tasks...",
	"正在读取文本…": "Reading text...",
	"正在读取记忆…": "Reading memory...",
	"正在读取资料库…": "Loading library…",
	"正在读取项目…": "Reading items...",
	正在输出: "Outputting",
	正常: "normal",
	正文: "Text",
	"正在运行或已暂停的子代理 {count} 个": "{count} running or paused sub-agent(s)",
	此容器: "This container",
	"此操作不可撤销，将": "This operation cannot be undone and will",
	"此文件将交给系统默认应用处理。": "This file will be handed over to the system default application for processing.",
	此模块暂不可用: "This module is temporarily unavailable",
	此模块未启用: "This module is not enabled",
	此电脑: "This computer",
	此节点: "This node",
	此节点暂不支持可视化配置: "This node does not currently support visual configuration",
	步: "Step",
	步骤: "Steps",
	"步：": "Step:",
	每: "Every",
	"每 {0} 秒": "Every {0} seconds",
	每天: "Every day",
	"每天 {0}": "Every day {0}",
	每月: "Monthly",
	"每月 {0} 日 {1}": "{0} day {1} of every month",
	"每月日期必须是 1 到 31": "Monthly day must be 1 to 31",
	每月第几天: "Day of the month",
	每次新建: "New each time",
	已创建任务的项目与固定会话不可更换: "The project and fixed session of an existing task cannot be changed.",
	"原固定会话未确认，可保留绑定或改为每次新建": "The original fixed session could not be verified. Keep it or create a new session each time.",
	"处理失败，可移除后重新添加": "Attachment unavailable. Remove it and add it again.",
	每行一个: "one per line",
	"每隔（秒）": "every (seconds)",
	水平居中: "Center horizontally",
	"汇总昨天以来的会话进展、完成事项与待跟进项，生成不超过 6 条的口述摘要。只读分析，不改动文件。": "Summarize the session progress, completed items, and items to be followed up since yesterday, and generate an oral summary of no more than 6 items. Read-only analysis, no changes to the file.",
	汇聚: "Join",
	"汇聚具名输入并收集为对象。": "Aggregate named input and collect into objects.",
	"没有匹配「{0}」的结果 — 换个关键词，或切到「全部」看看其他范围": "No results matching \"{0}\" — change the keyword, or switch to \"All\" to see other ranges",
	没有匹配的供应商: "No matching supplier",
	没有匹配的文件: "No matching files",
	没有匹配的模型: "No matching model",
	没有匹配的模型组: "No matching model group",
	没有匹配的模式: "No matching pattern",
	没有匹配的节点: "No matching node",
	没有匹配的项目: "No matching items",
	没有匹配结果: "No matching results",
	没有可切换的插件模式: "No plug-in mode to switch to",
	没有找到匹配的工具: "No matching tool found",
	没有正在登记的后台进程: "No background process being registered",
	没有长期后台进程: "No long-term background process",
	"注入优先级（越小越靠前）": "Injection priority (the smaller the higher the priority)",
	注入到上下文的提示文本: "Tip text injected into context",
	注册: "Register",
	注释: "Comment",
	"注释.{0}": "Comment.{0}",
	浅色: "light color",
	浅色从: "light color from",
	"浅色使用象牙白承载石墨标记，暗色反转为石墨底与象牙标记。": "The light color uses ivory white to carry the graphite mark, and the dark color is reversed to a graphite base and ivory mark.",
	"浅色使用雾蓝到奶油白，暗色使用墨绿到蓝黑背景，其他界面层保持中性。": "Use fog blue to cream white for light colors, dark green to blue-black background for dark colors, and keep other interface layers neutral.",
	浅色开始时间: "Light color start time",
	测试: "Test",
	测试失败: "Test failed",
	测试超时: "Test timed out",
	测试通过: "Test passed",
	浏览: "Browse",
	"浏览…": "Browse…",
	"浏览了{0}个目录": "{0} directories browsed",
	"浏览了{0}个目录…": "{0} directories browsed...",
	浮梦: "Floating Dreams",
	海洋渐变: "Ocean Gradient",
	消息附件: "Message attachment",
	淡灰: "light gray",
	深色: "Dark",
	深色从: "Dark color from",
	深色开始时间: "Dark start time",
	添加: "Add",
	"添加一个 OpenAI Compatible 或其他模型供应商": "Add an OpenAI Compatible or other model provider",
	添加一条简短说明: "Add a short description",
	添加供应商: "Add supplier",
	添加到: "Add to",
	添加到当前会话: "Add to current session",
	添加到收藏: "Add to Favorites",
	添加到文件夹: "Add to folder",
	添加已有模型: "Add existing model",
	添加模型: "Add model",
	"添加现有模型，或创建一个新模型": "Add an existing model, or create a new one",
	"添加节点…": "Add node...",
	"添加节点：{0}": "Add node: {0}",
	添加计划: "Add plan",
	添加附件: "Add attachment",
	清单: "List",
	清理历史: "Clear history",
	"清理失败：{0}": "Cleanup failed: {0}",
	清空全部: "Clear all",
	清除: "Clear",
	"清除“全部工具”后，可以单独选择需要开放的工具。": "After clearing \"All Tools\", you can individually select the tools that need to be opened.",
	清除搜索: "Clear search",
	清除节点目录搜索: "Clear node directory search",
	渐变角度: "Gradient angle",
	温度: "Temperature",
	激活: "Activate",
	"激活会固定当前工作流 revision": "Activation will pin the current workflow revision",
	"激活失败：{0}": "Activation failed: {0}",
	"激活状态刷新失败：{0}": "Activation status refresh failed: {0}",
	"灰线：未上报缓存": "Gray line: cache not reported",
	灰色区压缩: "Gray area compression",
	灵感构思: "Inspirational Ideas",
	"点击“生成配对码”开始配对。": "Click \"Generate Pairing Code\" to start pairing.",
	"点击选项直接提交；也可以写下你的处理方式，回车或点「发送」。": "Click the option to submit directly; you can also write down your handling method, press Enter or click \"Send\".",
	"点此申请 API key": "Click here to apply for API key",
	"然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。": "Then follow the execute-plan process to load the goals and steps into the list of the current session, and then start work step by step.",
	"然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工；方案文件的更新写回它原来的位置。": "Then follow the execute-plan process to load the goals and steps into the list of the current session, and then gradually start work; the update of the plan file is written back to its original location.",
	版本不符: "Version mismatch",
	版本信息: "Version information",
	"版本；切换后立即生效。": "Version; effective immediately after switching.",
	状态: "Status",
	"状态消息 (可选)": "Status message (optional)",
	"状态：{0}": "Status: {0}",
	生图: "Raw pictures",
	"生成 {0}": "Generate {0}",
	生成中: "Generating",
	生成图片: "Generate image",
	生成工具输入: "Generate tool input",
	生成配对码: "Generate pairing code",
	"用 LamTools 手机端查看会话、继续任务并处理审批。Core 仍只监听本机地址。": "Use LamTools mobile to view conversations, continue tasks, and process approvals. Core still only listens to local addresses.",
	用一句话说明要怎么处理: "Explain in one sentence what to do",
	"用于侧边栏中的项目辨识。": "Used for item identification in the sidebar.",
	用户: "User",
	用户上传: "User upload",
	用户名: "Username",
	用户指令导航: "User command navigation",
	用户消息: "User message",
	电脑: "Computer",
	画布元素: "Canvas element",
	画布元素操作: "Canvas element operations",
	画布布局工具: "Canvas layout tool",
	界面: "Appearance",
	界面密度: "Interface Density",
	界面语言: "Interface language",
	留空不限: "No limit to leaving blank",
	留空以保留现有密钥: "Leave blank to retain existing key",
	留空时使用目录名称: "Use directory name when left empty",
	"留空时直连；填写后使用 http://127.0.0.1:端口。": "Direct connection when left blank; use http://127.0.0.1: port after filling in.",
	登录: "Login",
	"登录 / 账号": "Login/Account",
	"登录后在手机上配对，这里会列出已配对的设备。": "After logging in, pair on the phone. The paired devices will be listed here.",
	"登录状态与已配对的设备。": "Login status with paired device.",
	的: "of",
	"的模型。": "Model of .",
	"目录 ": "Directory",
	"目录名 + frontmatter name": "directory name + frontmatter name",
	"目录路径（工作区相对或绝对）": "Directory path (workspace relative or absolute)",
	目标: "Target",
	目标与待发送输入: "Target and input to be sent",
	相关设置: "Related settings",
	相册: "Photo album",
	相机: "Camera",
	知识关系: "Knowledge Relationships",
	知识图谱: "Knowledge Graph",
	知识层级: "Knowledge Hierarchy",
	知道了: "Got it",
	"确定删除“{0}”及其内部 {1} 个元素？此操作不可撤销。": "Are you sure you want to delete '{0}' and {1} elements inside it? This action cannot be undone.",
	确认: "Confirm",
	确认删除: "Confirm deletion",
	确认放弃修改: "Confirm to abandon modification",
	确认清理: "Confirm cleanup",
	确认清理队列: "Confirm cleanup queue",
	确认移除: "Confirm removal",
	"确认（{0}秒）": "Confirm ({0} seconds)",
	禁止: "Forbidden",
	"禁用技能 {0}": "Disabled skill {0}",
	"禁用插件 {0}": "Disable plugin {0}",
	离线: "Offline",
	秒: "seconds",
	移出组: "Move out of group",
	移动: "Move",
	移动端专用: "Mobile only",
	移动端快捷操作: "Quick operations on mobile terminal",
	移动设备: "Mobile device",
	移除: "Remove",
	"移除 {0}": "Remove {0}",
	移除计划: "Remove plan",
	移除记录: "Remove record",
	"移除进程 ": "Remove process",
	"空值表示无条件；表达式不满足时，下游会跳过。": "A null value means unconditional; when the expression is not satisfied, the downstream will be skipped.",
	空闲: "Idle",
	"窗口（秒）": "Window (seconds)",
	立即安装: "Install now",
	端口: "Port",
	笔记: "Notes",
	笔记关系图: "Note relationship diagram",
	笔记关联: "Note association",
	笔记助手: "Note Assistant",
	笔记库: "Note library",
	笔记总体关系图: "Overall relationship diagram of notes",
	笔记文件树: "Note file tree",
	笔记来源: "Note source",
	笔记节点: "Note node",
	第: "No.",
	"第 {0} / {1} 项": "Item {0}/{1}",
	"第 {0} 条用户指令，共 {1} 条": "User command {0} of {1} in total",
	"第 {0} 条角色分配必须选择建议模型。": "Role assignment {0} must select a proposed model.",
	"第 {0} 条角色分配的任务类型不能为空。": "The task type of role assignment {0} cannot be empty.",
	"第 {0} 条角色分配的最低思考强度不能高于最高思考强度。": "The minimum thinking intensity assigned to role {0} cannot be higher than the maximum thinking intensity.",
	"第 {0} 行": "Line {0}",
	"第 {0}/{1} 段": "Paragraph {0}/{1}",
	等待: "Waiting",
	等待中: "Waiting",
	等待事件: "Wait for event",
	等待你的选择: "Waiting for your choice",
	"等待外部事件后继续执行。": "Wait for external events before continuing execution.",
	等待选择: "Waiting for selection",
	等待回答: "Waiting for an answer",
	策略: "Strategy",
	"策略作用于工作流运行；被限制的运行会进入可重试暂停态，不占用执行槽。": "The policy applies to workflow runs; restricted runs will enter a retryable pause state and do not occupy execution slots.",
	筛选资料: "Filter resources",
	筛选资料库: "Filter library",
	"管理 web_search 工具使用的搜索引擎内核与网络代理，保存到 websearch 插件配置后即时生效。": "Manage the search engine core and network proxy used by the web_search tool, which will take effect immediately after saving to the websearch plug-in configuration.",
	"管理事件钩子。未信任的 Hook 不会执行，需在此审核后启用。": "Management event hooks. Untrusted Hooks will not be executed and need to be enabled after this review.",
	管理你的知识: "Manage your knowledge",
	管理定时任务: "Manage scheduled tasks",
	"管理已发现的 Skills，禁用后不会出现在斜杠命令中；新建技能写入用户级技能目录，Agent 按需 load_skill 调取。": "Manage discovered Skills. After being disabled, they will not appear in the slash command; new skills are written to the user-level skills directory, and the Agent calls load_skill on demand.",
	"管理已安装的插件，开关它们带来的界面与工具。": "Manage installed plug-ins and switch the interfaces and tools they bring.",
	"管理模型接入、供应商配置与默认模型选择。": "Manage model access, supplier configuration and default model selection.",
	管理目标: "Management target",
	类型: "Type",
	"类型 {0}": "Type {0}",
	粉色: "Pink",
	粘贴: "Paste",
	"粘贴失败：当前环境无法读取剪贴板": "Paste failed: Clipboard cannot be read by the current environment",
	系统: "System",
	系统打开: "System open",
	"系统提示词…": "System prompt word...",
	索引可用: "Index available",
	索引异常: "Index exception",
	索引未检查: "Index not checked",
	紧凑: "Compact",
	紫色: "Purple",
	紫蓝渐变: "purple-blue gradient",
	红色: "red",
	纯文本: "Plain text",
	"纯色层级更安静，并以清晰实线边界维持长期工作的可读性。": "Solid color levels are quieter and maintain readability for long-term work with clear solid borders.",
	纵向分布: "Vertical distribution",
	终止进程: "Terminating process",
	"终止进程 ": "Terminating process",
	"终止这个回合？": "Terminate this turn?",
	结束: "End",
	结果: "Result",
	"结果上限 limit（默认 5，1-20）": "Result upper limit limit (default 5, 1-20)",
	结论: "Conclusion",
	"给 Sunday 发消息...": "Message Sunday...",
	"给 Sunday 发送任务...": "Send task to Sunday...",
	"继承全局策略：{0}": "Inherit global policy: {0}",
	"继承全局（当前：{0}）": "Inherit global (current: {0})",
	继续编辑: "Continue editing",
	"继续问…": "Keep asking...",
	绿色: "green",
	缓存: "Cache",
	缓存命中率: "Cache hit rate",
	"缓存（": "Cache (",
	编排: "Orchestration",
	编辑: "Edit",
	"编辑 {0}": "Edit {0}",
	编辑供应商: "Edit Supplier",
	编辑右侧面板布局: "Edit right panel layout",
	编辑定时任务: "Edit scheduled tasks",
	编辑工作流: "Edit workflow",
	编辑待发送内容: "Edit content to be sent",
	编辑文件: "Edit file",
	编辑条件: "Edit conditions",
	编辑模型: "Edit model",
	编辑消息: "Edit message",
	编辑笔记全文: "Edit the full text of the note",
	编辑节点: "Edit node",
	编辑连线条件: "Edit connection conditions",
	缺少可打开的附件标识: "Missing openable attachment identifier",
	缺少可读取的文本路径: "Missing readable text path",
	网关: "Gateway",
	网关运行中: "Gateway is running",
	网格吸附已关闭: "Grid snapping is turned off",
	网格吸附已开启: "Grid snapping is on",
	网格视图: "Grid view",
	置顶: "Pinned",
	置顶会话: "Pinned conversation",
	置顶项目: "Pinned item",
	翻译: "Translation",
	耗时: "Time consuming",
	"耗时 ": "Time consuming",
	"耗时 {0} s": "Took {0} s",
	"耗时 —": "Time consuming —",
	聊天: "Chat",
	聚焦选中: "Focus selected",
	"背景板 / 侧边栏": "Background/Sidebar",
	能力: "Ability",
	能力分类: "Ability Classification",
	"能力的模型。保存到": "Model of capabilities. save to",
	自动: "Auto",
	自动检查: "Automatic check",
	"自动模式按 WSL → Git Bash → PowerShell 的顺序选择可用 shell；手动选择的 shell 不可用时也会按此顺序回退。": "Automatic mode selects available shells in the order WSL → Git Bash → PowerShell; it also falls back in this order when the manually selected shell is unavailable.",
	"自动继续的内存阈值（GB）": "Memory threshold for auto-continue (GB)",
	"自动继续的内存阈值（GB）：可用内存 = 物理内存 + 页面文件还能分配的量。调高更保守，但要等更久。": "Memory threshold for automatic continuation (GB): available memory = physical memory + the amount that the page file can still allocate. Turning it up is more conservative, but it will take longer.",
	"自动（内置声明）": "Automatic (built-in declaration)",
	自定义: "Custom",
	"自定义工作流节点。": "Custom workflow node.",
	自定义接口: "Custom interface",
	自定义证书: "Custom certificate",
	自检: "Self-test",
	"自迭代 (loop)": "self-iteration (loop)",
	节流: "Throttling",
	"节流 {0}s": "Throttling {0}s",
	节点: "Node",
	"节点 {0} · 画布元素 {1}": "Node {0} · Canvas element {1}",
	节点分类: "Node classification",
	节点参数: "Node parameters",
	节点已对齐: "Nodes are aligned",
	节点已横向分布: "Nodes have been distributed horizontally",
	节点已纵向分布: "Nodes have been distributed vertically",
	节点标题: "Node title",
	节点目录: "Node directory",
	节点目录筛选: "Node directory filtering",
	"英 {0} 美 {1}": "UK {0} US {1}",
	"范围 {0}-{1} 行": "Range {0}-{1} rows",
	"范围进度，尚未独立评估": "Scope progress, not independently evaluated",
	草稿: "Draft",
	莓果渐变: "Berry Gradient",
	"莓紫、灰蓝与青绿的横向渐变。": "Horizontal gradient of raspberry purple, gray blue and turquoise.",
	获取网页: "Get web page",
	"获取网页 {0}": "Get web page {0}",
	蓝色: "blue",
	行: "OK",
	行内代码: "Inline code",
	"补齐缺少的端口（": "Complete missing ports (",
	表单说明: "Form description",
	表格: "Table",
	覆盖: "Overwrite",
	"规则会统一追加到 sub_agent 调用纪律之后。任务类型匹配时，为主 Agent 提供建议的子代理类型、模型与思考强度范围。": "Rules will be appended uniformly after the sub_agent calls the discipline. When the task type matches, the main agent is provided with suggested sub-agent types, models and thinking intensity ranges.",
	视图切换: "View switching",
	视觉: "Vision",
	角色: "Role",
	角色分配: "Role assignment",
	解释: "Explanation",
	解锁: "Unlock",
	"解锁 {0}": "Unlock {0}",
	触发器: "Trigger",
	"触发器 ID 不能为空": "Trigger ID cannot be empty",
	"触发器 ID 已存在：{0}": "Trigger ID already exists: {0}",
	"触发器 {0}": "Trigger {0}",
	触发器列表: "Trigger list",
	"触发器已保存。": "Trigger saved.",
	触发器激活: "Trigger activated",
	触发器类型: "Trigger type",
	计划: "Planning",
	计划更新失败: "Scheduled update failed",
	"计划：{0} 步": "Plan: {0} steps",
	"让 agent 完成的目标…": "Let the agent complete the goal...",
	记忆: "Memory",
	记忆名称: "Memory name",
	"记忆就是普通文件：写在这里的，助手在之后的每个会话里都能读到。": "Memories are just ordinary files: what you write here can be read by the assistant in every subsequent session.",
	记忆档位: "Memory gear",
	记忆续跑: "Memory continuation",
	记忆编辑: "Memory Editing",
	记忆阅读: "Memory Reading",
	设为预设首选: "Set as default preference",
	设备: "Device",
	"设备 ID": "Device ID",
	设备与工作环境: "Equipment and Work Environment",
	设置: "Settings",
	设置分区: "Set partition",
	"设置界面语言、网络连接与运行偏好。": "Configure the interface language, network connection, and runtime preferences.",
	设计创作: "Design Creation",
	询问: "Ask",
	该供应商下还没有模型: "There are no models under this supplier yet",
	该目录已在列表中: "The directory is already in the list",
	该组还没有模型: "There are no models for this group yet",
	该连线已经存在: "The connection already exists",
	详情: "Details",
	详细调整: "Detailed adjustments",
	"说明何时使用，供 Agent 检索": "Indicate when to use, for Agent to retrieve",
	"说明希望如何处理…": "Indicate how you would like to handle...",
	"请先保存工作流并解决冲突，再激活触发器": "Please save the workflow and resolve conflicts before activating the trigger",
	"请先新增供应商，再添加模型": "Please add a supplier first and then add a model",
	"请先添加供应商/模型（设置 → 模型与供应商）": "Please add a provider/model first (Settings → Models).",
	请先选择会话: "Please select a session first",
	请先选择供应商: "Please select a supplier first",
	"请填写必填输入：{0}": "Please fill in the required input: {0}",
	请求中: "Requesting",
	"请输入有效 JSON：{0}": "Please enter valid JSON: {0}",
	"请选择完整归档的保存位置…": "Please select a location to save the complete archive...",
	读: "Read",
	"读取 {0}": "Reading {0}",
	读取中: "Reading",
	"读取中…": "Reading...",
	"读取了{0}个文件": "{0} files read",
	"读取了{0}个文件…": "{0} files read...",
	读取失败: "Read failed",
	读取定时任务失败: "Failed to read scheduled task",
	读取文件: "Reading file",
	读取运行记录失败: "Failed to read run history",
	"读取运行记录…": "Reading running records...",
	"读取运行详情失败：{0}": "Failed to read run details: {0}",
	调度: "Scheduling",
	调度方式: "Scheduling method",
	调整主界面: "Adjust the main interface",
	"调整内容区的信息密度。": "Adjust the information density of the content area.",
	调整子代理面板宽度: "Adjust subagent panel width",
	调整宽高: "Adjust width and height",
	调整控件: "Adjust controls",
	"调整此任务的执行时间、指令和运行方式。": "Adjust the execution time, instructions, and running mode of this task.",
	调整背景板和侧边栏: "Adjust background panel and sidebar",
	调整输入栏: "Adjust input fields",
	调用: "Call",
	"调用 MCP 工具": "Call MCP tool",
	"调用一次 (none)": "Called once (none)",
	"调用了{0}个工具": "{0} tools called",
	"调用另一个工作流。": "Calling another workflow.",
	"调用智能体执行任务，可按需使用工具。": "Call the agent to perform tasks and use tools as needed.",
	"象牙白与石墨灰的纯色主题。": "Solid color theme of ivory white and graphite gray.",
	负责人: "Person in charge",
	"负责逐工具能力边界，不在这里重复配置。": "Responsible for defining tool capability boundaries and will not repeat the configuration here.",
	账号: "Account",
	账号与设备: "Accounts and Devices",
	"账号绑定命令将在桌面 Tauri 运行时启用。": "The account binding command will be enabled when desktop Tauri is running.",
	资料: "Resources",
	"资料 / 记忆 / 方案 — 一个入口三块内容。": "Resources / Memory / Plans — three sections in one place.",
	资料库: "Library",
	"资料库 › {0}": "Library › {0}",
	"资料库 › 资料": "Library › Resources",
	资料库分区: "Library sections",
	资料库还是空的: "The library is empty",
	资源: "Resources",
	超时: "Timeout",
	"超时 ": "Timeout",
	"超时 (秒)": "Timeout (seconds)",
	"超时秒数 timeout": "Timeout seconds timeout",
	"超时（秒）": "Timeout (seconds)",
	超高: "Extra high",
	跟随系统: "Follow the system",
	"跨项目共享的记忆 — 模型在会话里读它，你在这里整理它。": "Memory shared across projects — the model reads it in session and you organize it here.",
	"跨项目查找会话、消息、方案与文件。": "Find sessions, messages, projects and files across projects.",
	路径: "path",
	跳过: "Skip",
	转到注册: "Go to registration",
	转换: "Conversion",
	"转换（兼容）": "Conversion (compatible)",
	轻: "Low",
	输入: "Input",
	"输入你的回答…": "Enter your answer...",
	"输入关键词搜索任务、插件或文件": "Enter keywords to search for tasks, plug-ins or files",
	"输入内容...": "Enter content...",
	"输入内容…": "Enter content...",
	"输入必须是对象：{0}": "Input must be an object: {0}",
	"输入必须是数字：{0}": "Input must be numeric: {0}",
	"输入必须是数组：{0}": "Input must be an array: {0}",
	输入栏: "Input field",
	"输入框里的“询问 / 自动 / 完全访问”是当前会话的实时状态；切换到自动或完全访问会立即放行待审批操作。": "\"Ask/Auto/Full Access\" in the input box is the real-time status of the current session; switching to Auto or Full Access will immediately release the pending approval operation.",
	输入端口: "Input port",
	输入端口类型: "Input port type",
	输入输出: "Input and output",
	输出: "Output",
	"输出工作流结果。": "Output workflow results.",
	"输出格式（文本说明，可选）": "Output format (text description, optional)",
	输出端口: "Output port",
	"输出端口 = JSON 字段（强制 JSON 输出）": "Output port = JSON field (force JSON output)",
	"输出端口 = JSON 键名（stdout 是 JSON 时自动拆分）": "Output port = JSON key name (stdout is automatically split when it is JSON)",
	"输出端口 = 给同名变量赋值": "Output port = assign a value to a variable with the same name",
	输出端口类型: "Output port type",
	"输出预设的常量值。": "Output the preset constant value.",
	过程: "Process",
	过程图标颜色: "Process icon color",
	过程图标颜色十六进制值: "Process icon color hex value",
	运行: "Run",
	"运行 ID": "Run ID",
	"运行 {0}": "Running {0}",
	"运行一条 Shell 命令。": "Run a shell command.",
	运行与适配: "Operation and Adaptation",
	运行中: "Running",
	"运行中…": "Running...",
	运行事件: "Running event",
	运行历史: "Run history",
	运行命令: "Run command",
	运行失败: "Run failed",
	"运行失败：{0}": "Run failed: {0}",
	运行整个工作流: "Run the entire workflow",
	运行时: "Runtime",
	运行模式: "Run mode",
	运行模式与权限参数: "Running mode and permission parameters",
	"运行模式与权限：{0} · {1}": "Running mode and permissions: {0} · {1}",
	运行模式选项: "Run mode options",
	运行此节点: "Running this node",
	运行状态: "Running status",
	运行策略: "Run policy",
	运行结果: "Running results",
	"运行节点…": "Running node...",
	运行详情: "Operation details",
	运行输入: "Run input",
	"运行输入必须是 JSON 对象": "Run input must be a JSON object",
	"运行输入（JSON，可选）": "Run input (JSON, optional)",
	运行进度: "Running progress",
	运行链路: "Running link",
	返回: "Back",
	返回主会话: "Return to main session",
	返回主界面: "Back to main view",
	返回会话: "Return to session",
	"返回会话（Esc）": "Return to session (Esc)",
	返回列表: "Return to list",
	返回学习: "Return to study",
	返回对话: "Return to conversation",
	返回登录: "Return to login",
	还原: "Restore",
	"还没有 Markdown 笔记。": "There are no Markdown notes yet.",
	还没有供应商: "No supplier yet",
	"还没有内容。": "No content yet.",
	还没有定时任务: "There is no scheduled task yet",
	还没有工作模式: "No working mode yet",
	"还没有归档 — 在文件卡片的菜单里「归到文件夹」就会出现在这里。": "Not archived yet - \"Archive to Folder\" in the menu of the file card will appear here.",
	"还没有摘要 — 打开写第一段。": "No abstract yet - open to write first paragraph.",
	"还没有收藏的方案 — 在方案卡片的菜单里「添加到收藏」。": "There is no favorite solution yet - \"Add to Favorites\" in the menu of the solution card.",
	还没有方案: "No plan yet",
	还没有模型组: "No model group yet",
	还没有运行历史: "No running history yet",
	"还没有运行记录。": "There is no running record yet.",
	还没有项目有记忆: "No project has memory yet",
	这一层还没有文件: "There is no file for this layer yet",
	这一行没有可打开的文件路径: "There is no openable file path at this line",
	"这个子代理还没有产生过程记录。": "This subagent has not generated process records.",
	这个文件夹还是空的: "This folder is still empty",
	"这个文件夹还是空的 — 点右上角「新建方案」，它会建在这里。": "This folder is still empty - click \"New Solution\" in the upper right corner and it will be created here.",
	"这个文件夹里还没有记忆文件。": "There are no memory files in this folder yet.",
	这个模式可以使用全部工具: "All tools can be used in this mode",
	"这个状态下暂无任务。": "There are no tasks in this state.",
	"这个状态下暂无方案。": "There is no solution in this state.",
	"这个账号还没有已登记设备。": "This account has no registered devices.",
	"这些信息用于连接模型服务。": "This information is used to connect to the model service.",
	"这些设置只作为新会话的起点，不会静默改变已经运行的任务。": "These settings only serve as a starting point for new sessions and do not silently change already running tasks.",
	这条消息没有可用的回合: "No rounds available for this message",
	"这段引用在文档中出现多次，无法安全锁定；请在编辑态框选。": "This reference appears multiple times in the document and cannot be safely locked; please select it in the editing mode.",
	这片记忆还是空的: "This memory is still empty",
	"这里还没有可显示的知识点；先在学习会话中让 AI 建立知识网。": "There are no knowledge points to display here yet; let the AI build the knowledge network in the learning session first.",
	这里还没有子文件夹: "There are no subfolders here yet",
	进度: "Progress",
	进程日志: "Process log",
	进行中: "In progress",
	进阶: "Advanced",
	"远程图片仅在 Study 中显示：{0}": "Remote images are displayed only in Study: {0}",
	"远端工作流有更新，请处理冲突": "The remote workflow has been updated, please handle the conflict.",
	"连接一个可用的模型服务。": "Connect to an available model service.",
	连接信息: "Connection information",
	连接异常: "Connection exception",
	连线已更新: "Connection updated",
	迭代模式: "Iteration mode",
	"追加加载的文件（addition）": "Additional loaded file (addition)",
	退出条件: "Exit condition",
	"退出条件（Python 表达式）": "Exit condition (Python expression)",
	"退出码 ": "Exit code",
	"退出码 {0}": "Exit code {0}",
	退出账号: "Log out of account",
	"适合长时间处理任务与配置。": "Suitable for long-term processing tasks and configurations.",
	适应画布: "Fit to canvas",
	"选中文字后右键，即可解释、询问或翻译。": "Right-click after selecting the text to explain, ask or translate.",
	选填: "Optional",
	"选填，如限速、用途、注意事项等": "Optional, such as speed limit, purpose, precautions, etc.",
	"选填，留空时使用模型 ID": "Optional, use model ID if left blank",
	选择: "Select",
	"选择 {0}": "Select {0}",
	"选择一个工作目录，系统会为项目准备基础配置。": "Select a working directory and the system will prepare the basic configuration for the project.",
	"选择一个已登记的项目继续工作。": "Select a registered project to continue working.",
	"选择主题随系统变化、固定在一个模式，或按时段自动切换。": "Choose the theme to change with the system, be fixed in a mode, or automatically switch according to time periods.",
	选择供应商: "Select supplier",
	"选择官方模板，或手动填写服务信息。": "Select the official template, or fill in the service information manually.",
	选择工作模式: "Select working mode",
	"选择工作流 JSON 文件": "Select workflow JSON file",
	选择工作环境: "Select work environment",
	选择已有照片: "Select existing photo",
	选择已登记项目: "Select registered items",
	"选择应用界面的显示语言。不会更改对话内容或模型的回答语言。": "Choose the app’s display language. Conversation content and model response language stay unchanged.",
	选择或填写项目地址: "Select or fill in the project address",
	"选择或输入模型 ID": "Select or enter model ID",
	选择模型: "Select model",
	选择模型组: "Select model group",
	"选择模板后，按官方页面申请 API key；免费模型通常有额度或容量限制。": "After selecting a template, apply for an API key from the official page; free models usually have quota or capacity limits.",
	选择此目录: "Select this directory",
	选择目录: "Select directory",
	选择要放入: "Select to put",
	选择附件来源: "Select attachment source",
	选择项目: "Select item",
	"选择项目后查看成果库。": "View the results library after selecting a project.",
	选择项目目录: "Select project directory",
	透明度: "Transparency",
	"逐工具白名单、工具模式与扩展权限分别管理": "Manage tool whitelist, tool mode and extended permissions separately",
	通用: "General",
	通用文件夹: "Universal folder",
	通过对话创建笔记: "Create notes from conversations",
	速率限制: "Rate limiting",
	"遍历数组 (map)": "Traverse array (map)",
	配图: "Illustration",
	配对新设备: "Pairing a new device",
	配置: "Configuration",
	"配置 sub_agent 调用提示词，指导主 Agent 如何与何时委派子 Agent（model/mode 等）。": "Configure sub_agent call prompt words to guide the main Agent how and when to delegate sub-Agents (model/mode, etc.).",
	"配置任务的执行时间、指令和运行方式。": "Configure the execution time, instructions and running mode of the task.",
	配置完成: "Configuration completed",
	配置文件: "Configuration file",
	配置模型供应商: "Configure model provider",
	采用远端版本: "Use remote version",
	重做: "Redo",
	"重做（Ctrl/Cmd+Shift+Z）": "Redo (Ctrl/Cmd+Shift+Z)",
	重合区域: "Overlapping area",
	"重合区域：": "Overlapping area:",
	重命名: "Rename",
	"重命名会话 {0}": "Rename session {0}",
	"重命名失败：{0}": "Rename failed: {0}",
	重命名方案: "Rename scheme",
	重命名模型组: "Rename model group",
	重新下载: "Redownload",
	重新显示首次引导: "Reshow first boot",
	重新检查: "Recheck",
	重试: "Try again",
	重试中: "Retrying",
	"重试中 {0}/{1}": "Retrying {0}/{1}",
	重试次数: "Number of retries",
	重连中: "Reconnecting",
	钩子: "Hook",
	钩子·已信任: "Hook·Trusted",
	链接: "Link",
	锁定选中内容: "Lock selection",
	错误处理: "Error handling",
	错误输出: "Error output",
	"长期驻留（轮次结束后继续运行）": "Long-term residence (continue running after the end of the round)",
	问题: "Problem",
	间隔: "Interval",
	间隔秒数: "Interval seconds",
	"间隔触发器需要 every_seconds": "Interval trigger requires every_seconds",
	"阈值需要是 0.5 到 1024 之间的数字（GB）": "Threshold needs to be a number between 0.5 and 1024 (GB)",
	"队列 ID": "Queue ID",
	队列与历史: "Queues and History",
	队列优先级: "Queue priority",
	"队列刷新失败：{0}": "Queue refresh failed: {0}",
	队列视图: "Queue view",
	队列运行详情: "Queue operation details",
	防抖: "Anti-shake",
	"防抖 {0}s": "Anti-shake {0}s",
	防抖模式: "Anti-shake mode",
	附件: "Attachment",
	"附件上传失败：{0}": "Attachment upload failed: {0}",
	附件预览失败: "Attachment preview failed",
	附件预览已读取: "Attachment preview has been read",
	降级输出: "Downgraded output",
	降级输出端口: "Downgrade output port",
	降级默认值: "Downgrade defaults",
	"限速 {0}/{1}s": "Speed limit {0}/{1}s",
	随轮次结束清理: "Clean up at the end of the round",
	隐藏已移除: "Hide removed",
	"雾蓝到奶油白的浅色渐变。": "Light gradient from fog blue to creamy white.",
	需压缩: "Compression required",
	需确认: "Confirmation required",
	需要你确认: "Need your confirmation",
	"需要你确认，共 {0} 项": "Need your confirmation, {0} items in total",
	青色: "cyan",
	面板: "Panel",
	音视频: "Audio and video",
	顶对齐: "Top alignment",
	项: "Item",
	项目: "Projects",
	"项目作用域的 sub_agent 配置，会覆盖全局配置。留空保存可回退到继承的全局 / 内置默认。": "The project-scope sub_agent configuration will override the global configuration. Leave blank to fall back to inherited global/built-in defaults.",
	"项目作用域的元信息与 AGENTS.md 指令。": "Project-scoped metainformation with AGENTS.md directives.",
	"项目保存工作目录、会话和运行配置。你也可以打开已使用过的目录。": "Project saves working directory, session and run configuration. You can also open a directory that has been used.",
	"项目列表不可用，无法进入项目记忆": "Project list is not available, project memory cannot be entered",
	项目名称: "Project name",
	项目图标: "Project icon",
	项目图标与颜色: "Project icons and colors",
	项目地址: "Project address",
	项目外观: "Project Appearance",
	"项目将保存在当前设备。": "The project will be saved on the current device.",
	"项目尚未配置覆盖；选择策略并保存后，仅写入当前项目。": "The project has not been configured with overrides; after selecting the policy and saving, only the current project is written.",
	项目成果库: "Project results library",
	项目操作: "Project Operations",
	"项目文件和自动生成的 AGENTS.md 将存放在此目录。": "The project files and automatically generated AGENTS.md will be stored in this directory.",
	项目目录: "Project directory",
	项目规则: "Project Rules",
	项目记忆: "Project memory",
	"项目记忆按项目归档 — 先选一个项目，再整理它的记忆。": "Project memories are archived by project - first select a project and then organize its memories.",
	项目设置: "Project settings",
	项目设置分区: "Project settings partition",
	"项目里进出的文件 — 用户上传、中间产物与最终产物。": "Files in and out of the project—user uploads, intermediate products, and final products.",
	项目颜色: "Item color",
	"项；文件本身不会被删除。": "Item; The file itself will not be deleted.",
	预览: "Preview",
	"预览 {0}": "Preview {0}",
	预览排版: "Preview layout",
	预设颜色: "Default color",
	预设首选: "Default preference",
	频率: "Frequency",
	颜色: "color",
	"颜色节点、透明度与界面密度": "Color nodes, transparency and interface density",
	风险扫描: "Risk Scan",
	首个执行: "First execution",
	首次任务: "First mission",
	首次使用引导: "First time boot",
	验证: "Verification",
	验证未通过: "Authentication failed",
	高: "High",
	"高危命令默认需要运行前确认（自动批准模式除外）。": "High-risk commands require confirmation before running by default (except in automatic approval mode).",
	高级工具白名单: "Advanced Tools Whitelist",
	高级设置: "Advanced settings",
	高级调整: "Advanced adjustments",
	"高级适配 JSON": "Advanced Adaptation JSON",
	"高级适配 JSON 必须是对象": "Advanced Adaptation JSON must be an object",
	默认: "Default",
	"默认值（空=哨兵跳过）": "Default value (empty = sentinel skipped)",
	"默认内核 provider": "Default kernel provider",
	默认多模态解析模型: "Default multimodal parsing model",
	"默认审批策略保存失败，已回滚：{0}": "The default approval policy failed to save and has been rolled back: {0}",
	默认搜索内核: "Default search kernel",
	默认模型: "Default model",
	"（国内可达，推荐）· bing（英文/分词正常词可用）· ddg（海外备胎）。 外部工具（GPL/AGPL 等独立进程）经 subprocess/http 接入，需手动配置 JSONC。": "(Domestic reachable, recommended) · bing (English/normal participle words available) · ddg (overseas spare tire). External tools (independent processes such as GPL/AGPL) are accessed via subprocess/http and need to manually configure JSONC.",
	"（支持": "(Supported",
	"（无）": "(none)",
	"（日志为空）": "(Log is empty)",
	"（暂无日志输出）": "(No log output yet)",
	"（检查网络后重试）": "(Check the network and try again)",
	"（空指令）": "(empty command)",
	"（统一配置目录）。项目级规则请在「项目设置 → 项目」内编辑，两者会相加注入系统提示词。": "(Unified configuration directory). Please edit project-level rules in \"Project Settings → Project\", and the two will be added together to inject system prompt words.",
	"（还没有内容）": "(no content yet)",
	"（还没有摘要）": "(no summary yet)",
	"（默认 work_root）": "(default work_root)",
	"（默认模型）": "(default model)",
	"＋ 新增模型": "+ Add new model",
	"＋ 新建供应商": "+ Create new supplier",
	"＋ 追加文件": "+ append file",
	"，且无法恢复。": ", and cannot be restored.",
	"，但没有适用于本平台的安装包（可到发布页查看）": ", but there is no installation package suitable for this platform (you can check it on the release page)",
	"，全局叠加到每个工作区（工作区自己的 load_context.jsonc 在其上叠加）。CLI：": ", globally overlays to each workspace (the workspace's own load_context.jsonc overlays on top of it). CLI:",
	"，移动端为应用私有技能目录）。": ", the mobile terminal is the application private skill directory).",
	"，里面的条目也会一起删掉": ", the entries inside will also be deleted together.",
	"：暂无可配置参数": ": No configuration parameters yet",
	"thinking.off": "Off",
	"保存修改？": "Save changes?",
	丢弃修改: "Discard changes",
	"未能保存，请检查修改后重试。": "Could not save. Check your changes and try again.",
	自动恢复阈值: "Automatic resume threshold",
	子代理指南: "Sub-agent guide",
	代理地址: "Proxy address",
	直连地址: "Direct connection addresses",
	"CA 证书": "CA certificate",
	"请填写必填项并检查输入格式。": "Complete the required fields and check the input format.",
	"配置已保存，但未能完成同步：{0}": "Settings were saved, but synchronization failed: {0}",
	继续运行: "Resume",
	重试启动: "Retry startup",
	"新插件系统（预览）": "New plugin system (preview)",
	"与当前插件页互不影响。这里只验证清单、启停和卸载。": "Independent from the current plugin page. This preview only verifies the manifest, enablement and uninstall.",
	"还没有插件。在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。": "No plugins yet. Drop a plugin.json with only name and version into a plugin root and it will appear.",
	禁用: "Disable",
	没有声明能力: "No capabilities declared",
	"声明错误：{0}": "Declaration error: {0}",
	"加载错误 {0}": "Load errors {0}",
	"卸载 {0}？data 目录会保留。": "Uninstall {0}? The data directory is kept.",
	"已卸载 {0}，data 目录保留。": "Uninstalled {0}; the data directory was kept.",
	会修改数据: "Changes data",
	"sha256（可选）": "sha256 (optional)",
	"{0} 条匹配": "{0} matches",
	"内核（不可替换）": "kernel (not replaceable)",
	"加载配置中…": "Loading settings…",
	压缩包: "Archive",
	可替换模块: "replaceable module",
	"字段 {0} 需要合法的 JSON。": "Field {0} requires valid JSON.",
	"已保存 {0} 的配置。": "Saved settings for {0}.",
	"当前环境没有桌面窗口，插件窗口只能在桌面端打开。": "No desktop window in this environment; plugin windows open on the desktop app only.",
	"打开窗口 {0}": "Open window {0}",
	收起配置: "Collapse settings",
	"更新（同名替换，data 保留）": "Update (replaces same name, keeps data)",
	"查行为表：模块名或片段（如 prompt、plugin_system.host）": "Search behavior table: module name or fragment (e.g. prompt, plugin_system.host)",
	查询: "Search",
	没有声明依赖: "No declared dependencies",
	"清单、启停、安装、更新与卸载都在这里。": "Manifests, enable/disable, install, update and uninstall all live here.",
	"确定执行 {0}？": "Run {0}?",
	"确定执行 {0}？该操作会修改数据。": "Run {0}? This action modifies data.",
	"自定义配置面板加载失败：{0}": "Failed to load the custom settings panel: {0}",
	"这个插件没有可配置项。": "This plugin has no settings.",
	筛选文档: "Filter documents",
	"Wiki 目录": "Wiki contents",
	目录: "Contents",
	文档导航: "Document navigation",
	没有匹配的文档: "No matching documents",
	没有可用的文档: "No documents available",
	"data 目录会保留": "the data directory is kept",
	"{0} / {1}": "{0} / {1}",
	"{0} 个已启用": "{0} enabled",
	"{0} 个插件": "{0} plugins",
	"{0} 个需要处理": "{0} need attention",
	"依赖：{0}": "Dependencies: {0}",
	入口: "Entry points",
	全局: "Global",
	"分屏打开 {0}": "Open {0} in split view",
	"卸载 {0}": "Uninstall {0}",
	"卸载插件？": "Uninstall plugin?",
	启动失败: "Start failed",
	"启用 {0}": "Enable {0}",
	"在插件根目录放一个只有 name 和 version 的 plugin.json 就会出现。": "Add a plugin.json with only name and version to the plugin root and it will appear here.",
	声明错误: "Declaration error",
	复制安装路径: "Copy install path",
	安全模式已跳过: "Skipped in safe mode",
	安装或更新插件: "Install or update a plugin",
	安装来源: "Install source",
	安装来源地址: "Install source address",
	已停止: "Stopped",
	"已安装 {0}": "Installed {0}",
	"已更新 {0}": "Updated {0}",
	"换个关键词，或清除筛选条件。": "Try another keyword, or clear the filters.",
	"插件代码已更新，重启应用后模块覆盖和全局脚本将生效。": "Plugin code was updated. Restart the app to apply module overrides and global scripts.",
	插件配置: "Plugin configuration",
	"搜索插件、能力或路径": "Search plugins, capabilities or paths",
	收起安装: "Close installer",
	"更新会覆盖同名插件，data 目录会保留。": "Updating replaces a plugin with the same name and keeps its data directory.",
	未声明能力: "No capabilities declared",
	"本地目录、压缩包或链接，三种来源共用一条流程。": "Local folder, archive or link: all three share one flow.",
	查询行为表: "Search behavior table",
	"模块名或片段（如 prompt、plugin_system.host）": "Module name or fragment (e.g. prompt, plugin_system.host)",
	正在切换: "Switching",
	正在启动: "Starting",
	"没有加载错误。": "No load errors.",
	没有匹配的插件: "No matching plugins",
	没有描述: "No description",
	清除筛选: "Clear filters",
	"禁用 {0}": "Disable {0}",
	等待启动: "Waiting to start",
	筛选插件: "Filter plugins",
	缺失: "missing",
	行为表查询与加载错误: "Behavior table search and load errors",
	诊断与行为表: "Diagnostics and behavior table",
	运行就绪: "Ready",
	还没有插件: "No plugins yet",
	需要处理: "Need attention",
	"（缺 {0}，可用 pip 安装；不阻止安装）": " (missing {0}; install with pip; installation is not blocked)",
	自定义配置面板加载失败: "Failed to load the custom configuration panel",
	无法加载插件: "Could not load plugins",
	"检查后台连接后再试一次。": "Check the backend connection and try again.",
	再试一次: "Try again",
	"QQ robot": "QQ robot",
	插件页面: "Plugins view",
	源代码与许可证: "Source and licenses",
	"当前显示缓存目录；安装时会重新核对 GitHub 最新发布。": "Showing the cached catalog. Installation checks the latest GitHub release again.",
	插件市场: "Plugin market",
	"从 GitHub 安装插件": "Install plugins from GitHub",
	插件能力: "Capabilities",
	"暂时无法获取市场目录，请检查网络后重试。": "The catalog is unavailable. Check your connection and retry.",
	"正在连接插件市场…": "Connecting to the plugin market…",
	版本暂不可用: "Version unavailable",
	"独立发布，按需安装。网络拓展可用时自动优化下载，安装前校验文件。": "Independently released, installed on demand. Network Exploration optimizes downloads when available; packages are verified before installation.",
	视频与字幕检索: "Video and transcript search",
	内容与信息: "Content and information",
	重新连接: "Reconnect",
	每日内容简报: "Daily content digests",
	消息与协作: "Messaging",
	刷B站: "Bilibili",
	"QQ 私聊与群聊": "QQ chats and groups",
	已安装: "Installed",
	"下载并校验中…": "Downloading and verifying…",
	持久会话: "Persistent sessions",
	消息提醒: "Message reminders",
	暂不可用: "Unavailable",
	changed: "changed",
	有新版本: "Update available",
	审批与文件投递: "Approvals and file delivery",
	"插件已安装，可在“已安装”中配置和管理。": "Plugin installed. Configure and manage it under Installed.",
	"把 Sunday 接入 QQ 私聊与群聊，保留会话、审批续跑与文件投递。": "Connect Sunday to QQ chats and groups with persistent sessions, approval continuation, and file delivery.",
	"读取视频字幕、整理值得看的内容，生成日报并发送提醒。": "Read video transcripts, curate content, generate daily digests, and send reminders.",
	"Assistant 显示": "Assistant display",
	"只影响界面显示：是否用气泡、是否自动拆分，以及显示的名称与头像；对话记录、上下文和消息协议都不变。": "Display only: whether replies use bubbles, whether they split automatically, and the shown name and avatar. Conversation history, context and the message protocol stay unchanged.",
	"Assistant 可选择是否使用消息气泡，开启后回复以气泡呈现，关闭时保持无边框正文。": "Choose whether Assistant replies use message bubbles. When on, replies appear as bubbles; when off they stay as borderless text.",
	使用消息气泡: "Use message bubbles",
	"自动气泡拆分会把一条长回复按段落与标题拆成多个气泡；代码块、公式和表格保持完整，关闭后整条回复只显示为一个气泡。": "Automatic splitting breaks a long reply into several bubbles at paragraphs and headings. Code blocks, formulas and tables stay intact; when off the whole reply shows as one bubble.",
	自动气泡拆分: "Automatic bubble splitting",
	"显示名称：留空时使用默认名称（Assistant）。": "Display name: leave empty to use the default name (Assistant).",
	"例如 Sunday": "For example, Sunday",
	"头像：上传一张图片并调整裁切；留空时显示名称首字母。": "Avatar: upload an image and adjust the crop. Leave empty to show the first letter of the name.",
	头像: "Avatar",
	"例如 https://example.com/avatar.png": "For example https://example.com/avatar.png",
	图层: "Layers",
	元素: "Elements",
	未分层: "No layer",
	"在「{0}」内": "inside {0}",
	父层自动: "parent layer auto",
	"父层 z={0}": "parent z={0}",
	"自动层（按文档顺序，后绘制的在上）": "Auto sublayer inside the parent layer (document order; later painted on top)",
	关闭编辑器: "Close editor",
	收起面板: "Collapse panels",
	展开面板: "Expand panels",
	编辑模式: "Edit mode",
	"编辑模式已关闭，界面可正常操作。": "Edit mode is off; the interface behaves normally.",
	不保存修改并退出: "Discard changes and exit",
	"在界面上点选组件，或从下面选择。": "Click a component on the page, or pick one below.",
	"正在预览真实界面，修改会立即生效。": "Previewing the real interface; changes apply immediately.",
	属性: "Properties",
	"先选择一个组件。": "Select a component first.",
	"这个组件是业务入口，只能调整外观，不能移动或隐藏。": "This component is a workflow entry point; only appearance can change, not position or visibility.",
	文字颜色: "Text color",
	背景颜色: "Background color",
	"自动（跟随页面）": "Auto (follows the page)",
	锚点: "Anchors",
	横向: "Horizontal",
	纵向: "Vertical",
	不锚定: "Not anchored",
	横向锚点: "Horizontal anchor",
	纵向锚点: "Vertical anchor",
	横向距离: "Horizontal distance",
	纵向距离: "Vertical distance",
	"锚点=到父容器某条边的距离，不会小于 0。": "Anchors are distances to a parent edge and never go below 0.",
	自定义颜色: "Custom color",
	透明: "Transparent",
	主区域底色: "Main surface",
	主区域柔和底色: "Main soft surface",
	应用底色: "App backdrop",
	输入区底色: "Composer surface",
	控件底色: "Control surface",
	背景颜色令牌无效: "Invalid background color token",
	圆角: "Corner radius",
	间距: "Spacing",
	字号: "Font size",
	层级: "Layer order",
	"显示/隐藏图层": "Show or hide layer",
	"锁定/解锁图层": "Lock or unlock layer",
	"第 {0} 层": "Layer {0}",
	显示: "Visible",
	清除这个组件的修改: "Clear this component’s overrides",
	有未发布修改: "Unpublished changes",
	已同步: "Synced",
	发布: "Publish",
	受保护: "Protected",
	仅外观: "Appearance only",
	可编辑: "Editable",
	"文件不是有效的主题 JSON": "The file is not a valid theme JSON.",
	编辑布局: "Edit layout",
	打开编辑器: "Open editor",
	"进入可视化编辑器，调整组件的颜色、背景、圆角、字号与层级；修改会立即预览，发布后保存。": "Open the visual editor to adjust colors, backgrounds, corners, font size and layer order. Changes preview immediately and save when published.",
	基础样式: "Base styles",
	窄于: "Narrower than",
	按当前宽度加断点: "Add breakpoint at current width",
	删除这个断点: "Delete this breakpoint",
	"正在编辑窄屏覆盖，只影响该宽度以下。": "Editing a narrow override; it only applies below this width.",
	"正在编辑这一条，只影响它自己。": "Editing this one item only; it does not affect the rest.",
	横向位置: "Horizontal position",
	纵向位置: "Vertical position",
	背景素材: "Background image",
	选择图片: "Choose image",
	更换图片: "Replace image",
	图片位置: "Image position",
	图片缩放: "Image scale",
	拖动九宫格选择图片显示的部分: "Drag the grid to choose which part of the image shows",
	"九宫格就是实际显示的部分，拖动可直接改取景。": "The grid is the visible area; drag it to re-frame the image.",
	模板样式: "Style template",
	允许溢出组件: "Allow overflow",
	"图片过大，单张不能超过 1.5MB": "Image is too large; each file must be under 1.5MB",
	图片读取失败: "Failed to read the image",
	对齐与分布: "Align and distribute",
	右对齐: "Align right",
	垂直居中: "Center vertically",
	底对齐: "Align bottom",
	水平分布: "Distribute horizontally",
	垂直分布: "Distribute vertically",
	top: "Top",
	right: "Right",
	bottom: "Bottom",
	left: "Left",
	上: "Top",
	右: "Right",
	下: "Bottom",
	左: "Left",
	颜色样式: "Color style",
	纯色: "Solid",
	渐变: "Gradient",
	玻璃: "Glass",
	高透: "High transparency",
	低透: "Low transparency",
	高透玻璃: "High-transparency glass",
	低透玻璃: "Low-transparency glass",
	玻璃样式: "Glass style",
	"整个区域换成现成玻璃材质，不再单独调色。": "Replaces the whole area with our glass material; no separate tint editing.",
	适应方式: "Fit",
	铺满: "Cover",
	完整显示: "Contain",
	平铺: "Tile",
	拉伸: "Stretch",
	"支持 PNG、JPEG、GIF、WebP、AVIF、SVG；动图会照常播放。": "Supports PNG, JPEG, GIF, WebP, AVIF and SVG; animated images keep playing.",
	实验性功能: "Experimental features",
	实验性: "Experimental",
	"分屏文件预览（实验性）": "Split file preview (experimental)",
	"图片、音视频、PDF、Office 与 Markdown 文件会在内置分屏里直接打开。功能仍在完善，遇到显示异常可以关闭，改回默认应用打开。": "Images, audio, video, PDF, Office and Markdown files open directly in a built-in split pane. The feature is still being refined; turn it off to use the default app when something does not render correctly.",
	玻璃材质: "Glass material",
	"开启后整个区域变成玻璃表面，上面的颜色、渐变或图片就是它的着色。": "Turns the whole area into a glass surface; the color, gradient or image above provides its tint.",
	底色: "Base color",
	上传图片: "Upload image",
	缩放: "Zoom",
	请选择图片文件: "Please choose an image file",
	"图片不能超过 12 MB": "The image must be 12 MB or smaller",
	"图片读取失败，请换一张再试": "Could not read the image. Please try another one.",
	"这张图片打不开，请换一张再试": "This image cannot be opened. Please try another one.",
	"无法处理这张图片，请换一张再试": "This image cannot be processed. Please try another one.",
	拖动图片调整裁切位置: "Drag the image to adjust the crop",
	"拖动图片调整位置，用滑块缩放；圆圈内就是头像实际显示的部分。": "Drag the image to adjust its position and use the slider to zoom. The area inside the circle is what the avatar shows.",
	头像大小: "Avatar size",
	圆角率: "Corner roundness",
	分组名称: "Group name",
	"删除分组 {0}": "Delete group {0}",
	"删除分组？": "Delete group?",
	所属分组: "Group",
	按分组筛选: "Filter by group",
	新建分组: "New group",
	核心: "Core",
	移动到分组: "Move to group",
	管理分组: "Manage groups",
	"还没有分组。新建一个，把技能归类到瀑布流的各个分区。": "No groups yet. Create one to organize skills into sections of the wall.",
	"这个分组还没有技能。在卡片下方的分组菜单里把技能移进来。": "No skills in this group yet. Use the group menu on a card to move skills here.",
	重命名分组: "Rename group",
	按事件筛选: "Filter by event",
	"这个事件下没有 Hook。切回「全部」看看其他事件。": "No hooks for this event. Switch to \"All\" to see the rest.",
	"会话「{0}」已完成，点击打开": "Session \"{0}\" completed — click to open",
	"会话「{0}」执行失败，点击打开": "Session \"{0}\" failed — click to open",
	打开会话: "Open session",
	桌宠: "Desktop Pet",
	"展开其余 {0} 项": "Show {0} more",
	部分文件不存在: "Some files are missing",
	"调用 {0} 次": "Called {0} times",
	尚未调用: "Not used yet",
	"总调用 {0} 次": "{0} calls in total",
	关闭分屏: "Close pane",
	关闭最小屏: "Close the smallest pane",
	"内置浏览器还没就绪（宿主尚未注册浏览器入口）": "The built-in browser is not ready yet (the host has not registered its entry)",
	内置浏览器需要在桌面应用里使用: "The built-in browser is only available in the desktop app",
	"分屏 · {0} 个，已折叠（窗口太小）": "Split · {0}, folded (window too small)",
	"分屏已折叠 · {0} 块": "Split folded · {0} panes",
	"可拖可缩的小窗，不动当前布局": "A draggable, resizable small window that leaves the layout alone",
	"呈现形式：{0}": "Presentation: {0}",
	在当前页打开链接: "Open link in current page",
	"当前窗口放不下分屏：可先开启紧凑分屏，或把窗口调宽后重试": "Not enough room for a split pane: enable compact split, or widen the window and try again",
	打开浏览器: "Open browser",
	"把标签拖到这里，或者直接打开内容": "Drop a tab here, or open something",
	把网页提回前面: "Bring the page back to front",
	把网页置底: "Send the page behind (keep the frame)",
	"拖动中段调整 · 吸附 25/50/75（Alt 关闭）· 双击均分 · 右键更多操作 · Esc 撤回": "Drag the middle to resize · snaps to 25/50/75 (Alt off) · double-click to even out · right-click for more · Esc to undo",
	放回分屏: "Return to split",
	"无法读取剪贴板，请先复制一个链接": "Cannot read the clipboard. Copy a link first.",
	暂不提示: "Not now",
	松手放下: "Release to drop",
	"正在聚焦 {0}": "Focused on {0}",
	"没有找到 http(s) 链接": "No http(s) link found",
	浏览器: "Browser",
	"窗口太小，分屏已折叠": "Window too small — split view is folded",
	"窗口太小，分屏已折叠 · 点一下启用紧凑分屏": "Window too small — split view is folded · Click for compact split",
	"窗口放不下，分屏已收成折叠条": "Window too small — split folded into a strip",
	紧凑分屏: "Compact split",
	"紧凑分屏 {0}px": "Compact split {0}px",
	"聚焦 {0}": "Focus {0}",
	这块分屏还空着: "This pane is still empty",
	"这块屏已经到最小宽度，再拖也放不下": "This pane is already at its minimum width",
	退出紧凑分屏: "Exit compact split",
	"退出聚焦 (Esc)": "Exit focus (Esc)",
	"需要 {0}px，当前 {1}px": "Needs {0}px, currently {1}px",
	页面缩放: "Page zoom",
	"页面缩放 · 点击还原 100%": "Page zoom · click to reset to 100%",
	打开内容: "Open content",
	"打开内容…": "Open content…",
	辅助对话: "Side chat",
	文本编辑器: "Text editor",
	未命名: "Untitled",
	文件预览: "File preview",
	文件树: "File tree",
	向右分屏: "Split right",
	向下分屏: "Split down",
	两列: "Two columns",
	两行: "Two rows",
	左主右双: "Main left, two right",
	四格: "Quad grid",
	退出聚焦: "Exit focus",
	聚焦当前屏: "Focus this pane",
	恢复分屏: "Restore split",
	收起分屏: "Collapse split",
	关闭当前屏: "Close this pane",
	标签操作: "Tab actions",
	移到右侧新分屏: "Move to a new right split",
	移到下方新分屏: "Move to a new bottom split",
	"移到分屏 {0}": "Move to split {0}",
	关闭标签: "Close tab",
	合并这两块分屏: "Merge these two splits",
	交换这两块分屏: "Swap these two splits",
	分屏边界: "Split boundary",
	"分屏 {0}": "Split {0}",
	拖动角新建分屏: "Drag a corner to create a split",
	调整分屏大小: "Resize split",
	分屏标签: "Split tab",
	"关闭 {0}": "Close {0}",
	查看其他屏: "View another pane",
	悬浮浏览器: "Floating browser",
	以悬浮窗打开: "Open in a floating window",
	收回分屏: "Back to split",
	"只有网页可以在分屏 / 全屏 / 悬浮之间切换": "Only web pages can switch between split, focus and floating",
	"先打开一个网页，再切换呈现形式": "Open a web page first, then switch presentation",
	"先在分屏里打开一个网页，再切换呈现形式": "Open a web page in the split first, then switch presentation",
	关闭这个悬浮窗: "Close this floating window",
	呈现形式: "Presentation",
	"呈现形式：{0} · 点击切换": "Presentation: {0} · click to switch",
	"呈现形式：{0} · Ctrl+Shift+M 循环": "Presentation: {0} · Ctrl+Shift+M cycles",
	文件互传: "File transfer",
	收到的文件: "Received files",
	打开所在文件夹: "Show in folder",
	未命名文件: "Untitled file",
	等待对方接受: "Waiting for the other device",
	传输中: "Transferring",
	直连: "Direct",
	经中继: "Via relay",
	正在判定: "Checking",
	接收: "Receive",
	新: "New",
	"来自 {0}": "From {0}",
	"对方不在可信设备名单里，可能已被撤销授权。重新配对后再发送。": "The other device is not in the trusted list — its authorization may have been revoked. Pair again, then send.",
	"文件名不合法（空名、包含 .. 或系统保留名），换一个名字再发。": "Invalid file name (empty, contains .. or a reserved system name). Rename it and try again.",
	"传输参数不符合约定（块序号或块大小不对），这一次已被丢弃。": "Transfer parameters broke the contract (bad chunk index or size); this attempt was dropped.",
	"文件超过单文件 8 GiB 上限，请先分割再发。": "The file is over the 8 GiB single-file limit. Split it first.",
	"这次传输已经不在进行中（可能已过期或已被取消）。": "This transfer is no longer active (expired or already cancelled).",
	"同时在传的文件太多，等这一批传完再发。": "Too many files in flight. Wait for this batch to finish.",
	"写盘失败：对方磁盘已满，或接收目录不可写。": "Write failed: the other device's disk is full or its receive folder is not writable.",
	"收发字节数与约定不一致，文件不完整，已丢弃。": "Byte count does not match the agreement; the file is incomplete and was discarded.",
	"长时间没有新数据，传输已中断。": "No new data for a long time; the transfer was interrupted.",
	"传输已取消。": "Transfer cancelled.",
	"对方拒绝了这次传输。": "The other device rejected this transfer.",
	"传输出错，稍后可以重试。": "Transfer failed. You can retry later.",
	"这条记录没有落盘路径。": "This record has no saved path.",
	"还没有传输记录。在文件上点「发送到设备」就能开始。": "No transfers yet. Use “Send to device” on a file to start.",
	"还没收到过文件。对端发过来的文件会出现在这里。": "No received files yet. Files the other device sends appear here.",
	"这次发送不是本窗口发起的，重新从文件那里再发一次。": "This transfer was not started from this window; send it again from the file.",
	"未配对 · 先在这台设备上扫码配对": "Not paired · scan the code on that device first",
	"离线 · 打开对方设备上的远程连接后再发": "Offline · turn on Remote connection on that device, then send",
	"在线 · {0}": "Online · {0}",
	"没有选中文件。": "No file selected.",
	"只支持发送本机文件，这个路径在本机打不开。": "Only local files can be sent; this path cannot be opened on this machine.",
	"文件超过单文件 8 GiB 上限，请先分割。": "The file is over the 8 GiB single-file limit. Split it first.",
	"还没有可选设备。": "No devices available yet.",
	"这台设备还没配对，不能接收文件。": "This device is not paired, so it cannot receive files.",
	"这台设备当前离线，等它连上再发。": "This device is offline; send again once it connects.",
	"文件较大，传输期间保持两台设备都在线。": "Large file: keep both devices online during the transfer.",
	"这次走中继，速度会慢一些。": "This transfer goes through a relay and will be slower.",
	发送到设备: "Send to device",
	选择一台设备: "Choose a device",
	无法发送: "Cannot send",
	"这台电脑上还没有配对的设备。先在「设备连接」里配对。": "No paired devices on this computer yet. Pair one under Device connection first.",
	"发送没有开始：{0}": "Sending did not start: {0}",
	"发送没有开始。": "Sending did not start.",
	"正在读取设备…": "Reading devices…",
	"发送需要在桌面应用里使用。": "Sending is available in the desktop app.",
	"这台设备没有地址票，先在「设备连接」里重新扫码配对。": "This device has no address ticket. Rescan the pairing code in Devices first.",
	"发送中：{0}": "Sending: {0}",
	"这个语言暂时不支持翻译：{0}": "This language pair is not supported yet: {0}",
	"目标语言不能选「自动检测」。": "The target language cannot be “Auto detect”.",
	"原文和目标语言相同，不需要翻译。": "Source and target languages are the same, so there is nothing to translate.",
	"这块区域里没有可翻译的文字。": "There is no text to translate in this area.",
	"这台机器上还没有可用的文本模型。先在「设置 → 模型」里加一个，再回来翻译。": "No text model is available on this machine yet. Add one in Settings → Models, then translate again.",
	"读不到模型目录：{0}": "Could not read the model list: {0}",
	后端没有返回这次调用的编号: "The backend did not return a call id.",
	"模型没有返回译文，可以换一个模型再试。": "The model returned no translation. Try another model.",
	"这次翻译失败了，可以换一个模型再试。": "Translation failed. Try another model.",
	"翻译等待超时（{0} 秒）：模型一直没返回结果。": "Translation timed out after {0}s: the model never returned a result.",
	"翻译需要在桌面应用里运行。": "Translation runs in the desktop app only.",
	原文语言: "Source language",
	目标语言: "Target language",
	"正在翻译…": "Translating…",
	"用 {0} 翻译 · 译文属于不可信内容": "Translated with {0} · The translation is untrusted content",
	译文属于不可信内容: "The translation is untrusted content",
	填入说明: "Put in note",
	"复制没成功：点一下下面这段译文全选，按 Ctrl+C 复制": "Copy failed: click the translation below to select it all, then press Ctrl+C.",
	"模型返回的行数和原文对不上，逐行对照暂时不可用。": "The model returned a different number of lines, so line-by-line pairing is unavailable.",
	自动检测: "Auto detect",
	简体中文: "Simplified Chinese",
	繁體中文: "Traditional Chinese",
	English: "English",
	日本語: "Japanese",
	한국어: "Korean",
	"已开始发送：{0}": "Sending started: {0}",
	切换工作区布局: "Switch workspace layout",
	切换到别的子代理: "Switch to another sub-agent",
	还没有其他子代理: "No other sub-agents yet",
	切换主内容: "Switch main content",
	内容类型: "Content types",
	打开方式: "How to open",
	设为主区: "Set as main area",
	打开为浮层: "Open as overlay",
	固定到工作区: "Pin to workspace",
	已打开的内容: "Open content",
	主内容: "Main content",
	固定: "Pin",
	"固定到这里？": "Pin here?",
	"解除固定（恢复浮层）": "Unpin (back to floating)",
	"固定为分屏区域…": "Pin to split area…",
	"Agent 对话": "Agent chat",
	在主区打开浏览器: "Open browser in main area",
	在主区打开资料库: "Open library in main area",
	早上好: "Good morning",
	下午好: "Good afternoon",
	晚上好: "Good evening",
	"输入网址开始，或者把想查的东西写在这里": "Enter an address to start, or type what you want to find",
	搜索或输入网址: "Search or enter a web address",
	隐藏问候语: "Hide greeting",
	网页: "Web",
	回到输入栏: "Back to the input",
	打开分屏文件树: "Open the split file tree",
	打开资料库页面: "Open the library page",
	"上一个网页还在打开，稍等一下再试": "The previous page is still opening — try again in a moment",
	"这块分屏还没有空间显示网页：把窗口拉宽或把分屏拉大，网页就会在这里打开": "This split pane has no room for a page yet — widen the window or make the split bigger, and the page will open here",
	"打开网页超时（15 秒没有回应）": "Timed out opening the page (no response in 15 seconds)",
	置顶此窗口: "Bring this window to front",
	"收起窗口（内容不丢失）": "Hide this window (content is kept)",
	"收起的窗口 ({0})": "Hidden windows ({0})",
	与主区互换: "Swap with main area",
	"关闭浮层（内容保留）": "Close floating window (content kept)",
	"无法固定：窗口放不下": "Can't pin: the window is too small",
	"无法固定：分屏数量已达上限": "Can't pin: too many split regions",
	拖动调整大小: "Drag to resize",
	首页设置: "Home settings",
	问候语: "Greeting",
	"Browser 应用": "Browser apps",
	快捷入口: "Quick actions",
	隐藏快捷入口: "Hide quick actions",
	后退: "Back",
	前进: "Forward",
	停止加载: "Stop loading",
	网页地址: "Page address",
	更多: "More",
	"更多 · 当前会话 {0}": "More · current session {0}",
	页面: "Page",
	页内查找: "Find in page",
	缩小: "Zoom out",
	"页面缩放 {0}": "Page zoom {0}",
	"点击还原 100% · Ctrl+0": "Click to reset to 100% · Ctrl+0",
	放大: "Zoom in",
	用默认浏览器打开: "Open in default browser",
	交给系统里的浏览器: "Hand off to the system browser",
	清理该站点数据: "Clear site data",
	"Cookie、localStorage、IndexedDB、Service Worker；缓存不动": "Cookies, localStorage, IndexedDB, Service Worker; cache untouched",
	还没有可清理的站点: "No site to clear yet",
	清除证书放行记忆: "Forget certificate exceptions",
	"「继续访问」在本会话内会被记住，这里可以立刻失效": "Continue-anyway is remembered for this session; clear it here",
	还没有需要放行的站点: "No host is exempted yet",
	标签: "Tabs",
	新建标签: "New tab",
	在同一块分屏里开一个新标签: "Open another tab in this pane",
	这块浏览器不支持新建标签: "This browser cannot open new tabs",
	临时会话标签: "Temporary session tab",
	"关掉即清空，不留站点数据": "Gone when closed, no site data kept",
	临时会话在本版本不可用: "Temporary sessions are unavailable in this build",
	恢复关闭的标签: "Reopen closed tab",
	"呈现 · {0}": "Presentation · {0}",
	分屏: "Split",
	当前: "Current",
	"与对话并存，比例可拖": "Lives beside the chat; drag the ratio",
	聚焦全屏: "Focus fullscreen",
	"内容铺满，对话退成窄条 · Ctrl+Shift+F，Esc 退出": "Content fills the pane, chat shrinks to a strip · Ctrl+Shift+F, Esc to exit",
	悬浮窗: "Floating window",
	"可拖可缩的小窗，不动当前布局 · Ctrl+Shift+M 循环 · Ctrl+Shift+D 置底": "Draggable, resizable window that leaves the layout alone · Ctrl+Shift+M cycles · Ctrl+Shift+D sends it back",
	收起对话: "Collapse chat",
	展开对话: "Expand chat",
	"全屏时对话退成窄条，这里让它长高一点": "In fullscreen the chat is a strip; this makes it taller",
	下载: "Downloads",
	下载列表: "Download list",
	收起下载列表: "Hide download list",
	诊断: "Diagnostics",
	检查越权通道: "Check privileged channels",
	"验证网页拿不到 Tauri 接口（仅开发版）": "Verifies the page cannot reach Tauri APIs (dev builds only)",
	还没有网页: "No page yet",
	菜单打开时网页暂时让位: "The page steps aside while a menu is open",
	切换运行模式: "Switch run mode",
	"配对后，手机可以接手这台电脑上的会话。": "Once paired, your phone can take over conversations on this computer.",
	有设备等待确认配对: "A device is waiting for pairing approval",
	待确认设备: "Devices awaiting approval",
	"用 Sunday M 扫码后在这台电脑上确认配对。二维码 5 分钟内有效，每张仅供一台设备申请。": "Scan with Sunday M, then confirm pairing on this computer. Each QR code is valid for 5 minutes and accepts a request from one device.",
	"相机对不上焦时，复制配对码发到手机上粘贴也能连。": "If the camera won’t focus, copy the pairing code and paste it on your phone instead.",
	"二维码生成失败。可以重试，或复制配对码。": "Couldn’t generate the QR code. Try again or copy the pairing code.",
	"复制失败，请手动选中配对码。": "Couldn’t copy. Select the pairing code manually.",
	复制配对码: "Copy pairing code",
	停止本次远程访问: "Stop remote access for now",
	启动时自动开启远程访问: "Enable remote access at startup",
	"二维码 {0} 秒后失效": "QR code expires in {0} seconds",
	"二维码已过期，请重新生成": "The QR code expired. Generate a new one.",
	生成配对二维码: "Generate pairing QR code",
	重新生成: "Generate a new code",
	文档列表读取失败: "Couldn't load the document list",
	没有随包文档: "No bundled documents",
	"这个版本没有随包文档。": "This build has no bundled documents.",
	"Wiki 是随安装包分发的只读文档；重装或更新后再看。": "Wiki is a read-only document set shipped with the installer; reinstall or update to see it.",
	进入方案: "Open plans",
	"所有项目的方案都在这里 — 选一个项目进去看。": "Plans from every project live here — pick a project to open.",
	"还没有项目 — 先建一个项目，方案会写进它的「方案」文件夹。": "No projects yet — create one, and plans will be written into its 「方案」 folder.",
	先进入一个项目的方案: "Open a project's plans first",
	搜索位置: "Search locations",
	"全局与各项目的记忆都在这里 — 选一个位置进去看。": "Global and per-project memory live here — pick a location to open.",
	打开全局记忆: "Open global memory",
	先进入一个位置: "Open a location first",
	"还没有项目 — 先建一个项目，资料库会把文件归到它下面。": "No projects yet — create one and the library will file everything under it.",
	"专题 · {0}": "Topic · {0}",
	未分类: "Unclassified",
	设计状态: "Design status",
	草案: "Draft",
	生效: "Active",
	已归档: "Archived",
	已废弃: "Deprecated",
	实施状态: "Implementation",
	未实施: "Not started",
	实施中: "In progress",
	待验收: "Awaiting acceptance",
	已验收: "Accepted",
	专题: "Topic",
	保存信息: "Save info",
	复制全文: "Copy all",
	全部专题: "All topics",
	实施: "Implementation",
	排序: "Sort",
	最近修改: "Recently updated",
	"类型（可选）": "Type (optional)",
	"未分类 — 先写内容，之后再定": "Unclassified — write first, decide later",
	"PRD · 产品需求文档": "PRD · Product requirements",
	"SPEC · 技术规范": "SPEC · Technical spec",
	"DESIGN · 设计方案": "DESIGN · Design proposal",
	"RESEARCH · 调研方案": "RESEARCH · Research plan",
	"EXP · 实验方案": "EXP · Experiment plan",
	"PLAN · 实施方案": "PLAN · Implementation plan",
	"AUDIT · 审查方案": "AUDIT · Audit plan",
	"REPORT · 结果报告": "REPORT · Result report",
	"ARCH · 架构设计": "ARCH · Architecture",
	"ADR · 架构决策记录": "ADR · Architecture decision record",
	"RFC · 提案与讨论": "RFC · Proposal and discussion",
	"POC · 概念验证": "POC · Proof of concept",
	"TEST · 测试方案": "TEST · Test plan",
	"MIG · 迁移方案": "MIG · Migration plan",
	"SOP · 标准操作流程": "SOP · Standard operating procedure",
	"RCA · 根因分析": "RCA · Root cause analysis",
	讨论: "Discuss",
	"和助手讨论这份方案的目标、范围与前提": "Talk through its goal, scope and assumptions with the assistant",
	审查: "Review",
	请助手审查方案的合理性与可行性: "Ask the assistant to review whether the plan is sound and feasible",
	修订: "Revise",
	"按新想法修订这份方案，不重复创建": "Revise this plan for the new idea instead of creating another",
	"按这份方案开工，在新会话里推进": "Start working from this plan in a new session",
	检查落实情况: "Check what is done",
	对照方案核对实际做到了哪一步: "Check how far the work actually got against the plan",
	"与 Agent 讨论": "Discuss with the agent",
	审查方案: "Review the plan",
	"围绕它的目标、范围、约束与未答问题和我讨论；没定的事先问，不要替我拍板。": "Discuss its goal, scope, constraints and open questions with me; ask before deciding anything that is not settled — do not decide for me.",
	"审查它的目标、范围、约束与可执行性，指出遗漏、矛盾与过度设计；有问题写回方案或同专题的审查记录，不只给口头评价。": "Review its goal, scope, constraints and executability; point out omissions, contradictions and over-engineering. Write problems back into the plan or an audit note in the same topic, not just as spoken comments.",
	"按我这次的要求修订它：只改要求的部分，其余保持原样；有冲突的地方一并修正并告诉我。": "Revise it for what I asked this time: change only the requested parts and keep the rest; fix any contradiction that comes up and tell me.",
	"对照它核实实际落实情况：检查文件、测试与运行结果，逐条给出 PASS / PARTIAL / FAIL / UNVERIFIED / BLOCKED 和证据；没有证据的不算完成。": "Verify what was actually done against it: check files, tests and real runs; mark each item PASS / PARTIAL / FAIL / UNVERIFIED / BLOCKED with evidence. Without evidence it is not done.",
	"先用 read_file 读回这份方案（{0}）。": "First read the plan back with read_file ({0}).",
	"先用 read_file 读回这份方案，它属于项目「{0}」，存放在 {1}（当前项目之外，读取需要先申请访问批准）。": "First read the plan back with read_file. It belongs to project \"{0}\" and lives at {1} (outside the current project, so reading it needs an access approval first).",
	"对照仓库现状核对需求与步骤，有出入的地方先记下结论并更新方案文件；然后按 execute-plan 的流程把目标与步骤装进当前会话的清单，再逐步开工。": "Check the requirements and steps against the repository as it is; note any ruling where they differ and update the plan file. Then follow execute-plan to install the goal and steps on this session's checklist before working through them.",
	"处理方案《{0}》。": "Work on the plan \"{0}\".",
	"方案文件的修改写回它原来的位置，不要另建一份。": "Write changes back to the plan file in its original location; do not create another copy.",
	当前环境不支持选择文件: "This environment cannot pick files",
	全局搜索: "Global search",
	返回设置: "Back to settings",
	配对码: "Pairing code",
	粘贴长码: "Paste pairing code",
	配对长码: "Long pairing code",
	还没有项目: "No projects yet",
	"项目保存工作目录、会话和运行配置。": "Projects keep your working folder, conversations, and settings together.",
	"在手机或平板上使用这台电脑。新设备只需配对一次。": "Use this computer from your phone or tablet. Pair each new device once.",
	添加设备: "Add a device",
	"暂时无法生成二维码：{0}": "Could not generate a QR code: {0}",
	二维码已过期: "QR code expired",
	"只确认你刚才操作的设备。": "Confirm only the device you just used.",
	新设备: "New device",
	"设备标识 {0}": "Device ID {0}",
	"用 Sunday M 扫码，再回到这里确认设备。": "Scan with Sunday M, then return here to confirm the device.",
	"正在绘制二维码…": "Drawing the QR code…",
	"二维码生成失败。可重试，或使用配对码。": "Could not draw the QR code. Try again or use the pairing code.",
	查看配对码: "Show pairing code",
	"{0} 已连接。": "{0} is connected.",
	"已确认 {0}，它会自动连接。": "Confirmed {0}. It will connect automatically.",
	"已拒绝 {0}。如果是你的设备，请生成新码。": "Declined {0}. If it is your device, generate a new code.",
	"正在更新配对码…": "Updating the pairing code…",
	"打开手机或平板上的 Sunday M，准备扫码。": "Open Sunday M on your phone or tablet to scan the code.",
	重新生成二维码: "Generate a new QR code",
	更多连接选项: "More connection options",
	刷新状态: "Refresh status",
	"没有收到配对码，请重试。": "No pairing code was received. Try again.",
	"无法处理这条配对申请，请刷新后重试。": "Could not process this pairing request. Refresh and try again.",
	配对完成: "Pairing complete",
	"仅向可信设备出示，配对后此码失效": "Only share this code with a device you trust. It expires after pairing.",
	出示我的配对码: "Show my pairing code",
	只与可信设备配对: "Only pair with devices you trust",
	"在另一台设备上打开 Sunday，扫码连接这台电脑。": "Open Sunday on another device and scan this computer’s code.",
	"在哪里找到配对码？": "Where is the pairing code?",
	"在电脑上出示，手机或平板扫码": "Scan the code shown on the computer.",
	"在电脑的 Sunday 里打开「我的配对码」": "Open My pairing code in Sunday on your computer.",
	"在电脑的「设备连接」里，点本机卡片上的「连接此设备」。": "On the computer, open Device connections and select Connect this device on its card.",
	我的配对码: "My pairing code",
	或输入对方的配对码: "Or enter the other device’s code",
	扫码配对: "Scan to pair",
	放大二维码: "Enlarge QR code",
	查看电脑配对码: "Show computer’s code",
	"用手机或平板扫码，或复制完整配对码到另一台设备，再在出码电脑上确认。": "Scan with a phone or tablet, or copy the full code to the other device. Confirm on the computer that displayed the code.",
	电脑配对码: "Computer pairing code",
	粘贴完整配对码: "Paste the full pairing code",
	设备配对: "Pair devices",
	"请用另一台设备扫码，或复制下方配对码": "Scan with another device or copy the code below.",
	"请输入电脑上显示的完整配对码。": "Enter the full pairing code from the computer.",
	这台电脑: "This computer",
	连接其他设备: "Connect another device",
	配对: "Pair",
	配对帮助: "Pairing help",
	"等待确认超时，请重新配对。": "Approval timed out. Try pairing again.",
	"正在打开相机…": "Opening camera…",
	用刚才的配对码重试: "Retry with the same code",
	"二维码生成失败。请重试，或使用配对码。": "Couldn’t create the QR code. Try again or use the pairing code.",
	回到此窗口查看二维码: "Return to this window to see the QR code.",
	"当前版本不能代这台设备取码。请在该设备上打开「设备连接」。": "To get this device’s code, open Device connections on that device.",
	显示配对码: "Show pairing code",
	"正在准备二维码…": "Preparing QR code…",
	重置配对码: "Reset pairing code",
	连接此设备: "Connect this device",
	设备连接: "Device connections",
	重新读取: "Try again",
	"配对码已更新，请再点一次复制。": "The code changed. Tap Copy again.",
	"正在读取配对码…": "Getting the pairing code…",
	"复制失败，请手动选择配对码。": "Copy failed. Select the code to copy it manually.",
	"这台电脑暂无可用配对码，请先处理电脑上的配对申请。": "Handle the pending pairing request on the computer before getting a code.",
	"这台电脑当前未连接，无法读取它的配对码。": "This computer is offline. Its pairing code is unavailable.",
	"无法读取这台电脑的配对码，请确认电脑端支持此功能。": "Can’t get this computer’s code. Check that it supports sharing codes.",
	"正在使用另一台电脑，请切换后再读取配对码。": "Switch to this computer before getting its code.",
	其他设备: "Other devices",
	这台手机: "This phone",
	还没有其他已配对设备: "No other paired devices yet",
	"在对方电脑上打开「我的配对码」": "Open My pairing code on the other computer.",
	"在对方电脑的 Sunday 中，点本机卡片上的「我的配对码」。": "In Sunday on the other computer, select My pairing code on its local device card.",
	本机更多操作: "More options for this device",
	修改密码: "Change password",
	远程桌面: "Remote desktop",
	文件传输: "File transfer",
	已配对: "Paired",
	"已配对 · 远控密码已就绪": "Paired · Remote access password set",
	"已配对 · 当前连接": "Paired · Connected now",
	"已配对 · 已连接": "Paired · Connected",
	"已配对 · 当前使用": "Paired · In use",
	撤销配对: "Unpair",
	本机设备: "This device",
	当前使用: "In use",
	正在使用其他设备: "Using another device",
	切到本机: "Use this device",
	切换工作设备: "Switch to this device",
	后台保持连接: "Stay connected in the background",
	"开启后会显示一条低优先级通知，减少系统在后台把连接挂起。": "A low-priority notification helps keep your connection active.",
	"选择在哪里工作：这台手机，或一台配对过的电脑。": "Work on this phone or a paired computer.",
	更多操作: "More actions",
	断开: "Disconnect",
	只撤回远控: "Revoke remote control only",
	剪贴板: "Clipboard",
	允许此设备同步剪贴板: "Allow this device to sync the clipboard",
	查看密码: "View password",
	等待手机配对: "Waiting for a phone to pair",
	等待连接密码就绪: "Getting the connection password ready",
	允许连接本机: "Allow connections to this computer",
	本机已停止接受连接: "Incoming connections are off",
	允许其他设备连接本机: "Allow other devices to connect to this computer",
	"启动 Sunday 时自动允许连接本机": "Allow incoming connections when Sunday starts",
	"停止接受连接？已连接本机的设备会断开，正在接收的文件会中断。配对和启动设置不变。": "Stop accepting connections? Devices connected to this computer will disconnect and incoming file transfers will stop. Pairings and startup settings will not change.",
	本机配对码: "This computer’s code",
	输入对方配对码: "Enter the other device’s code",
	允许连接本机并显示配对码: "Allow incoming connections and show my code",
	"搜索供应商、网址或模型 ID": "Search provider, URL or model ID",
	更多供应商: "More providers",
	常用: "Popular",
	"{0} 个模型": "{0} models",
	显示更多: "Show more",
	"搜索模型 ID": "Search model IDs",
	"以字母或数字开头，可含点、下划线和短横线，最多 128 位": "Start with a letter or number. Dots, underscores and hyphens allowed. Up to 128 characters.",
	已有服务: "Existing server",
	下载运行组件: "Downloading runtime",
	正在校验并准备组件: "Verifying runtime",
	检查部署方案: "Checking setup",
	正在加载模型: "Loading model",
	"Strata 正在下载或加载模型": "Strata is preparing the model",
	下载显卡引擎: "Downloading GPU engine",
	准备模型文件: "Preparing model files",
	正在校验本机模型: "Checking local model files",
	"含约 0.9 GB 的视觉配套文件，本次只启用文本。": "Includes about 0.9 GB of vision files. Only text is enabled.",
	正在准备: "Preparing",
	无需下载模型: "No model download",
	本地服务: "Local server",
	本地模型: "Local models",
	此设备: "This device",
	"仅预览，不会安装或启动模型。": "Preview only. No model will be installed or started.",
	"可以先返回，任务会在后台继续。": "You can go back. Setup will continue in the background.",
	"停止将中断当前生成，保留模型文件和配置。": "Stopping ends the current response but keeps the model and settings.",
	已在模型目录中: "Already in catalog",
	添加到模型目录: "Add to catalog",
	模型来源: "Model source",
	预计下载: "Estimated download",
	磁盘可用: "Free disk space",
	原文件: "Source file",
	"另需下载显卡引擎，大小未计入上方估算。": "The GPU engine is an additional download, not included above.",
	运行组件目录: "Runtime folder",
	模型文件夹: "Model folder",
	重新选择: "Choose again",
	下载并启动: "Download and start",
	启动: "Start",
	可用空间不足: "Not enough disk space",
	"用显卡和内存协同推理。先看下载量，再决定是否启动。": "Use GPU and system memory together. Review the download size before you start.",
	模型版本: "Model version",
	"检查不下载模型。缺少 Strata 组件时需下载约 64 MB。": "This check only downloads missing Strata components (about 64 MB), not the model.",
	查看部署计划: "Review setup",
	"直接读取本机 GGUF，不复制原文件。请选择可信来源的模型。": "Open a trusted GGUF file directly. Sunday won’t copy it.",
	运行方式: "Run with",
	"首次启动需下载运行组件。": "First launch requires a runtime download.",
	"选择 GGUF": "Choose GGUF",
	连接正在运行的服务: "Connect to a running server",
	"仅查询本机的模型列表。请确认服务可信，模型实际在本地运行。": "Only lists models on this computer. Check that the server is trusted and runs them locally.",
	检测模型: "Find models",
	"仅添加所选型号，不切换当前对话。": "Adds the selected model without changing the current chat.",
	最近运行: "Recently used",
	准备启动: "Review and start",
	已添加本地模型: "Local model added",
	管理本地模型: "Manage local models",
	无需填写: "Not required",
	保存失败: "Couldn’t save",
	"选择已有账号的服务，或在这台电脑上运行模型。": "Connect a service you use, or run a model on this computer.",
	供应商与模型: "Providers and models",
	调用台: "Playground",
	模型与供应商视图: "Model settings view",
	"服务的模型列表已改变，请重新检测。": "The server’s models changed. Check again.",
	部署千问: "Run Qwen",
	"导入 GGUF": "Import GGUF",
	连接服务: "Connect",
	可用显存: "Free VRAM",
	可用内存: "Free RAM",
	工具调用通过: "Tool check passed",
	正在验证工具调用: "Testing tool calls",
	"未通过工具测试，仍可用于对话。": "The tool check failed. You can still use chat.",
	"检测未完成，请稍后重试。": "Check incomplete. Try again later.",
	"用于 Agent": "Use with Agent",
	"添加后，在对话的模型列表中选择它。不会替换当前模型。": "Once added, choose it in the chat model list. Your current model won’t change.",
	"占用更小，适合先在这台电脑上试用。": "Uses less space. A good starting point for this computer.",
	"使用更高精度的权重，需要更多空间。": "Higher-precision weights require more space.",
	未获取到设备信息: "Device information unavailable",
	更改: "Change",
	"目录不可用，请重新选择。": "Folder unavailable. Choose another.",
	"更改目录不会移动已有模型。": "Existing models stay where they are.",
	"Agent 工具调用": "Agent tools",
	"用随机样本验证模型能否调用工具并读回结果，不读取你的文件。": "Tests a tool call and its result using a random sample. None of your files are read.",
	重新检测: "Check again",
	验证工具调用: "Test tool calls",
	"加入模型目录后即可在 Agent 对话中选择。是否能使用工具取决于模型。": "Add a model to the catalog to select it in Agent chat. Tool support varies by model.",
	"无法连接 Hugging Face 时，可优先使用 hf-mirror.com 镜像。": "If Hugging Face is unreachable, try hf-mirror.com first.",
	优先使用镜像: "Prefer mirror",
	"此模型已停用。请先在模型目录中启用，再到对话里选择。": "Enable this model in the catalog before selecting it in chat.",
	"在对话的模型列表中选择此模型即可。": "Choose this model in the chat model list.",
	不使用: "Not used",
	"仅用 CPU": "CPU only",
	"估计为 SSD": "Likely SSD",
	"使用 hf-mirror.com 镜像": "Use hf-mirror.com",
	"可用内存或系统提交额度不足，请先关闭闲置应用。": "Not enough available memory or commit space. Close unused apps first.",
	含运行组件: "Runtime included",
	层数: "layers",
	"已有同名文件或目录异常，请更改文件夹。": "File conflict or unavailable folder. Choose another folder.",
	"当前显示本地清单，可切回 Hugging Face 重试。": "Showing the local catalog. Try switching back to Hugging Face.",
	"当前显示本地清单，可切换到 hf-mirror.com 重试。": "Showing the local catalog. Try switching to hf-mirror.com.",
	"按固定版本下载。实际占用与驱动和输入长度有关。": "Pinned version. Actual usage varies with drivers and input length.",
	无法访问: "Access denied",
	"无法读取内存余量，请刷新后重新检查。": "Cannot read available memory. Refresh to check again.",
	智能推荐: "Recommended",
	暂不适合: "Not a fit",
	未连接: "Offline",
	本机已有: "On device",
	"本机已有文件，启动前重新校验。": "Local file found. Its checksum will be verified before launch.",
	本机推荐: "Best fit for this device",
	"机械硬盘可以使用，改用 SSD 可缩短加载时间。": "An HDD works. An SSD can shorten load times.",
	查看更多: "Show more",
	模型大小: "Weights",
	"模型磁盘空间不足，请更改文件夹。": "Not enough space for the model. Choose another folder.",
	正在下载并校验模型: "Downloading and verifying weights",
	正在连接: "Connecting",
	版本已核对: "Revision matched",
	筛选模型: "Filter models",
	线程: "Threads",
	编程: "Code",
	请求受限: "Rate limited",
	轻量: "Small",
	"运行组件或临时目录所在磁盘空间不足。": "Not enough disk space for the runtime or temporary files.",
	适合本机: "Fits this device",
	预计内存: "Est. RAM",
	预计新增磁盘占用: "Extra disk space",
	预计显存: "Est. VRAM",
	"内存按完整权重留量，另为驱动保留至少 1 GiB 显存。": "RAM includes room for all weights. At least 1 GiB of extra VRAM is reserved for the driver.",
	"推荐基于当前可用资源。实际兼容性以启动结果为准。": "Estimates use current free resources. Launch to confirm compatibility.",
	使用镜像: "Use mirror",
	完成听写: "Finish dictation",
	语音输入: "Voice input",
	轻量中文: "Mandarin Lite",
	中英混说: "Chinese + English",
	"请允许 Sunday 使用麦克风后重试。": "Allow Sunday to use your microphone and try again.",
	"没有找到麦克风，请连接后重试。": "No microphone found. Connect one and try again.",
	"此版本暂不支持本地听写。": "This version doesn’t support local dictation.",
	"麦克风不可用，请检查设备后重试。": "Microphone unavailable. Check the device and try again.",
	"下载中断，请检查网络或 Sunday 代理设置。": "Download interrupted. Check your connection or Sunday’s proxy settings.",
	"无法保存语音包，请检查磁盘空间和写入权限。": "Couldn’t save this pack. Check free space and write access.",
	"语音包校验失败，请重新下载。": "This pack didn’t pass verification. Download it again.",
	"没有听清，请靠近麦克风再试一次。": "No speech detected. Move closer and try again.",
	"本机识别超时，请稍后重试。": "Dictation timed out. Try again in a moment.",
	"无法启动本地听写，请重试。": "Couldn’t start local dictation. Try again.",
	"请帮我整理今天的会议记录。": "Summarize today’s meeting notes.",
	"语音输入 · 右键管理语音包": "Voice input · Right-click for speech packs",
	本地听写: "Local dictation",
	正在连接麦克风: "Connecting microphone",
	正在听写: "Listening",
	正在整理文字: "Finishing up",
	取消听写: "Cancel dictation",
	"下载后可离线听写。只在本机识别，不保存录音。": "Download once, then dictate offline. Audio stays on this device and isn’t saved.",
	"普通话 · 低占用": "Mandarin · Low memory",
	"中文与英文 · 自动标点": "Bilingual · Auto punctuation",
	开始听写: "Dictate",
	下载进度: "Download progress",
	关闭面板后可继续下载: "Continues in the background",
	"说完点完成，文字会放进输入框，不会自动发送。": "Select Done to add your words to the draft. Nothing sends automatically.",
	"正在加载语音包，可以直接说话。": "Loading the speech pack. You can start speaking now.",
	连续语音: "Continuous speech",
	"自动分段，文字保存在本机，不保存录音。": "Splits speech into turns. Saves text on this device, not audio.",
	"无法在本机保存语音文字，请检查磁盘空间和写入权限。": "Couldn't save the transcript on this device. Check free disk space and write access.",
	"每轮自动分段，只留在本地。": "Each completed turn stays on this device.",
	下载连续语音组件: "Download speech detection",
	正在听你说: "Listening to you",
	"说完停一下，即可开始下一句。点完成会写入草稿。": "Pause briefly between turns. Select Done to add them to the draft.",
	保留已完成的文字: "Keep completed text",
	语音设置: "Voice setup",
	语音识别: "Speech recognition",
	语音播报: "Read aloud",
	"下载语音模块，在本机听写和播报。也可以稍后在设置里下载。": "Download voice modules to dictate and hear replies on this device. You can also download them later in Settings.",
	"下一步：语音": "Next: Voice",
	"把麦克风里的话转成文字。": "Turn what you say into text.",
	"用 sunday 的声音读出回复。": "Hear replies in the sunday voice.",
	"此设备不支持此语音模块。": "This voice module is not supported on this device.",
	"正在启动下载…": "Starting download…",
	正在后台准备语音模块: "Preparing voice module in the background",
	另一项下载正在进行: "Another download is in progress",
	"正在检查下载状态…": "Checking download status…",
	"暂时无法准备语音模块，请重试。": "Could not prepare the voice module. Try again.",
	"下载{module}": "Download {module}",
	示例语音: "Voice sample",
	"你好，欢迎来到 sunday": "你好，欢迎来到 sunday",
	"示例语音暂不可用。": "The voice sample is unavailable.",
	"随应用附带，无需下载模型。": "Included with the app. No model download needed.",
	"离开这里，下载也会继续。可在设置的语音页面查看进度。": "Downloads continue when you leave. Return to Voice settings to check progress.",
	"下载被拒绝，请检查权限后重试。": "Download was denied. Check permissions and try again.",
	"无法读取语音下载状态，请重试。": "Could not check voice download status. Try again.",
	"约 {size} 下载量": "About {size} to download",
	下载大小待确认: "Download size not yet known",
	"已下载 {received} / {total}": "Downloaded {received} / {total}",
	"已缓存，无需下载": "Cached · no download needed",
	"安装{module}": "Install {module}",
	"共享模型 {size}，CUDA 运行组件待定": "Shared model {size}; CUDA runtime size pending",
	应用与组件: "App & components",
	"下载在后台继续，随时回来查看。": "Downloads continue in the background. Come back anytime.",
	"{count} 个任务进行中": "{count} in progress",
	语音能力与应用更新: "Voice modules & app updates",
	文件下载: "Files",
	链接与浏览器文件: "From links & browser",
	"粘贴下载链接，或拖到这里": "Paste or drop a download link",
	"进行中 {count}": "Active {count}",
	"已完成 {count}": "Completed {count}",
	筛选文件下载: "Filter downloads",
	总速度: "Total speed",
	总量待确认: "Total size unknown",
	下载设置: "Download settings",
	下载详情: "Download details",
	同时下载: "Concurrent downloads",
	同时下载数量: "Concurrent download limit",
	失败重试: "Retries",
	失败重试次数: "Retry limit",
	全局限速: "Global speed limit",
	全局下载限速: "Global download speed limit",
	保存设置: "Save settings",
	开始下载: "Download",
	下载链接: "Download URL",
	更多选项: "Options",
	下载默认保存位置: "Default download folder",
	自动使用链接中的文件名: "Use the name from the link",
	并行数量: "Connections",
	本次限速: "Speed limit",
	下载限速: "Download speed limit",
	"SHA-256（可选）": "SHA-256 (optional)",
	下载完成后自动校验: "Verify automatically after download",
	线路: "Route",
	下载线路: "Download route",
	未命名下载: "Untitled download",
	双击打开文件: "Double-click to open",
	暂停下载: "Pause download",
	继续下载: "Resume download",
	展开下载详情: "Show download details",
	收起下载详情: "Hide download details",
	单任务限速: "Speed limit",
	下载速度限制: "Download speed limit",
	优先下载: "Download first",
	校验文件: "Verify file",
	还没有完成的文件: "No completed files yet",
	还没有下载记录: "No downloads yet",
	当前没有进行中的文件: "No active file downloads",
	"完成的文件会保留在这里。": "Completed files will appear here.",
	"粘贴链接，或从浏览器开始下载。": "Paste a link or download from your browser.",
	"约 {count} 秒": "About {count}s left",
	"约 {count} 分钟": "About {count}m left",
	等待传输: "Waiting for transfer",
	"下载失败，请检查链接或稍后重试": "Download failed. Check the link or try again later.",
	正在下载: "Downloading",
	正在校验: "Verifying",
	已是最新版本: "Up to date",
	安装更新: "Install update",
	停止: "Stop",
	准备: "Prepare",
	不限速: "Unlimited",
	"自动（跟随加速）": "Automatic",
	直接连接: "Direct connection",
	当前代理: "Current proxy",
	"{count} 个": "{count}",
	"{count} 次": "{count}",
	下载失败: "Failed",
	待恢复: "Ready to resume",
	跳过这段: "Skip this reply",
	停止播报: "Stop reading aloud",
	继续播报: "Resume reading aloud",
	"暂时无法控制播报。": "Could not control audio playback.",
	暂无可用的实时模型: "No realtime models available",
	语音与字幕: "Voice and subtitles",
	配置模型: "Set up models",
	字幕: "Subtitles",
	加入下载: "Add to downloads",
	已加入下载: "Added to downloads",
	查看下载: "View download",
	返回本地模型: "Back to local models",
	"正在提交…": "Submitting…",
	下载已暂停: "Download paused",
	可继续下载: "Download can be resumed",
	下载完成: "Download complete",
	下载已取消: "Download cancelled",
	"下载完成后继续启动。": "Launch continues after the download.",
	准备并启动: "Prepare and launch",
	"链接已填入，点「加入下载」": "Link filled in. Select Add to downloads.",
	"Tide 初版 · 256K 上限。首次下载约 26.8 GB 权重，已有文件自动复用。下载完成后继续部署。": "Tide initial release · Up to 256K. The first run downloads about 26.8 GB of weights, reuses existing files, and continues deployment when the download finishes.",
	保留上次配置: "Use previous configuration",
	切换: "Switch",
	"会停止 {active}，再启动 {target}": "Stops {active}, then starts {target}",
	当前模型: "current model",
	所选模型: "selected model",
	切换并启动: "Switch and start",
	未启动: "Not started",
	切换会停止当前模型: "Switching stops the current model",
	切换将停止当前模型: "Switching will stop the current model",
	"原模型不会重新下载。预计大小仅含缺少的模型配套；运行组件另计，本机已有文件待校验。": "The original model is not downloaded again. This estimate covers missing model files only; runtime components are separate. Existing files still need verification.",
	"原模型不会重新下载。本机已有的文件和运行组件待校验。": "The original model is not downloaded again. Existing files and runtime components are pending verification.",
	已用时: "Elapsed",
	开始对话: "Start a chat",
	当前文件: "Current file",
	当前阶段: "Current stage",
	"当前页面无法打开对话，请在模型目录中选择此模型。": "This page cannot open a chat. Select this model in the model catalog.",
	"新会话将直接使用此模型。": "New chat will use this model.",
	最近使用: "Recently used",
	"未找到已启用的本地模型，请刷新目录后重试。": "Enabled local model not found. Refresh the catalog and try again.",
	"未能创建新会话，请重试。": "Could not create a chat. Try again.",
	未能完成: "Could not complete",
	本机原文件: "Original local file",
	"本机已有，待校验": "Present locally, pending verification",
	本机模型: "Local models",
	模型文件: "Model files",
	模型文件与已有下载保留: "Model files and existing downloads are retained",
	模型文件总进度: "Overall model-file progress",
	模型配套已在本机: "Model files already present",
	模型配套文件: "Required model files",
	正在下载模型: "Downloading model",
	正在创建对话: "Creating chat",
	正在读取设备: "Reading device information",
	正在选择下载来源: "Choosing download source",
	"添加后开始新会话，不会替换其他会话的模型。": "Start a new chat after adding; other chats keep their models.",
	添加并开始对话: "Add and start chat",
	"继续使用上次的模型。不需要重新选择文件或配置。": "Use your last model without selecting the file or configuring it again.",
	"请先创建一个项目，再开始对话。": "Create a project first, then start a chat.",
	需要下载: "Download required",
	预计下载模型文件: "Estimated model download",
	预计下载运行组件: "Estimated runtime download",
	下载明细: "Download details",
	模型状态暂时无法刷新: "Model status temporarily unavailable",
	"正在重试；此提示不代表模型已停止。": "Retrying; this does not mean the model has stopped.",
	"上次状态：运行中": "Last known status: running",
	模型状态待刷新: "Model status pending refresh",
	"Easy Net · 统一下载": "Easy Net · Unified download",
	上下文未知: "Unknown context length",
	"下载、导入、发现或连接模型后，即可在这里管理。": "Download, import, discover or connect a model to manage it here.",
	下载中断: "Download interrupted",
	下载模型: "Download model",
	下载状态待刷新: "Download status needs refresh",
	个已加载结果: "results loaded",
	为这台电脑推荐: "Recommended for this PC",
	主文件: "Main file",
	"仅从库中移除这条记录？": "Remove only this library record?",
	仅显示模型文件: "Show model files only",
	仅移除记录: "Remove record only",
	你的模型库还是空的: "Your model library is empty",
	使用服务: "Use service",
	"使用本机原文件，不重复下载或复制。": "Use existing local files without downloading or copying them again.",
	全部来源: "All sources",
	全部模型: "All models",
	"共有配套与其他模型的文件将保留。": "Shared dependencies and other models' files will be retained.",
	准备中: "Preparing",
	删除模型文件: "Delete model files",
	加载更多: "Load more",
	原位置仍有副本: "Copies remain at the original location",
	"原始文件不会删除。": "Original files will not be deleted.",
	原生上下文: "Native context",
	发现常用服务: "Find common services",
	发现模型: "Discover models",
	"在线搜索官方、社区与不同版本": "Search official and community versions online",
	"在线目录 · 官方与社区版本": "Online catalog · Official and community versions",
	大小部分未知: "Some file sizes unknown",
	导入所选: "Import selected",
	导入模型: "Import models",
	"已移除记录；以下文件未能删除": "Record removed; these files could not be deleted",
	以下文件已保留: "These files were retained",
	"已移动模型；原位置仍有副本": "Model moved; copies remain at the original location",
	打开拖放区: "Open drop area",
	"扫描常见模型目录，也可以选择任意文件夹。": "Scan common model folders, or choose any folder.",
	扫描本机: "Scan this PC",
	"找到适合你的模型，或从已有文件与服务开始。": "Find a model that fits, or start with files and services you already have.",
	拖入模型文件或文件夹: "Drop model files or folders",
	"接入正在运行的推理服务，无需重新下载权重。": "Connect a running inference service without downloading weights again.",
	搜索任意模型或仓库: "Search any model or repository",
	搜索文件: "Search files",
	显示所有文件: "Show all files",
	"未在常用端口发现服务，可输入端口进行检测。": "No services found on common ports. Enter a port to check.",
	未找到匹配模型: "No matching models",
	未找到可导入的模型文件: "No importable model files found",
	未配置引擎: "Engine not configured",
	本机服务: "Local service",
	查找本机已有模型: "Find existing local models",
	查看分支与版本: "View branches and versions",
	检测: "Check",
	模型库: "Model library",
	模型库状态待刷新: "Library status needs refresh",
	模型链接: "Model link",
	正在扫描: "Scanning",
	正在移动: "Moving",
	正在移动文件: "Moving files",
	正在获取: "Fetching",
	"正在获取版本与文件…": "Fetching versions and files…",
	正在识别: "Resolving",
	正在读取模型库: "Reading model library",
	此来源暂不可用: "This source is temporarily unavailable",
	"此模型已加入供应商，请先从供应商移除后再删除模型记录。": "This model is registered with a provider. Remove it there before deleting its library record.",
	"永久删除此模型的文件？": "Permanently delete this model's files?",
	"没有符合当前硬件及 Agent 上下文要求的已验证推荐。仍可浏览所有模型。": "No verified recommendations meet this hardware and Agent context requirements. You can still browse all models.",
	版本: "Version",
	由运行引擎或外部服务管理: "Managed by the inference engine or external service",
	移动失败: "Move failed",
	移动完成: "Move complete",
	移动文件: "Move files",
	等待实际进度: "Waiting for actual progress",
	"管理已有模型和部署配置。": "Manage existing models and deployment settings.",
	管理文件: "Manage files",
	"粘贴仓库或具体文件链接，识别实际版本与文件。": "Paste a repository or file link to resolve the actual version and files.",
	统一下载: "Unified downloads",
	继续: "Resume",
	获取失败: "Acquisition failed",
	获取完成: "Acquisition complete",
	获取模型: "Get models",
	"获取模型不会自动启动。运行兼容性由模型文件和实际引擎确认。": "Acquiring a model does not start it. Runtime compatibility is confirmed by the model files and inference engine.",
	设为主文件: "Set as main file",
	"访问此仓库可能需要平台授权。": "Access to this repository may require platform authorization.",
	识别链接: "Resolve link",
	读取任务状态: "Reading task status",
	进入模型库: "Open model library",
	连接所选模型: "Connect selected models",
	连接本机服务: "Connect local service",
	选择扫描目录: "Choose scan folder",
	选择文件: "Choose files",
	选择文件夹: "Choose folder",
	选择本机模型文件或文件夹: "Choose local model files or folders",
	通过链接获取: "Get via link",
	部署配置: "Deployment settings",
	配套文件: "Dependency file",
	重新加入: "Add again",
	链接下载: "Download by link",
	首选: "Top pick",
	运行上下文: "Runtime context",
	状态待刷新: "Status needs refresh",
	正在加载: "Loading",
	"请先停止当前模型，再修改部署配置。": "Stop the current model before changing its deployment settings.",
	"推荐基于固定硬件配置。实际兼容性以启动结果为准。": "Recommendations use fixed hardware specifications. Actual compatibility is determined at startup.",
	建议上下文: "Suggested context",
	正在执行: "Running",
	等待你确认: "Waiting for your confirmation",
	子代理执行中: "Sub-agent running",
	执行失败: "Execution failed",
	最近活动: "Recent activity",
	暂无消息: "No messages yet",
	正在发送: "Sending",
	发送失败: "Send failed",
	接收结果待确认: "Receipt unconfirmed",
	确认接收结果: "Confirm receipt",
	重新编辑: "Edit again",
	"1 个附件": "1 attachment",
	"{0} 个附件": "{0} attachments",
	成功: "Succeeded",
	正在工作中: "Working",
	正在输入中: "Typing",
	空闲中: "Idle",
	电脑离线: "Computer offline",
	delegationBoard: "Task checklist",
	delegationEmpty: "No active delegation",
	delegationUnavailable: "Task status unavailable",
	delegationLoading: "Loading tasks",
	delegationRefresh: "Refresh",
	delegationClose: "Close",
	delegationMore: "Load more",
	delegationStageComplete: "Milestone complete",
	delegationOutcomePending: "Awaiting outcome confirmation",
	delegationViewTask: "View task",
	delegationComplete: "Completed",
	delegationFailed: "Failed",
	delegationCancelled: "Cancelled",
	delegationSkipped: "Skipped",
	delegationPaused: "Paused",
	delegationWaiting: "Waiting",
	delegationQueued: "Queued",
	delegationUnconfirmed: "Unconfirmed",
	delegationAccepted: "Accepted",
	delegationReceiptPending: "Awaiting receipt",
	delegationReceiptAccepted: "Delegated",
	delegationRunning: "Running",
	delegationBack: "Back to tasks",
	delegationOpenSession: "Open chat",
	delegationProgress: "Progress",
	delegationCreated: "Task delegated",
	待办: "Tasks",
	sundayHistoryReset: "Reset conversation",
	sundayHistoryResetDetail: "Previous conversation history will be archived, not deleted. Delegated tasks remain unaffected.",
	sundayHistoryResetConfirm: "Archive and reset",
	sundayArchiveDelete: "Delete",
	sundayArchiveRestore: "Restore",
	sundayArchiveRestored: "Restored",
	sundayArchiveRestoredDetail: "The summary was added to the current context as Markdown. Your conversation is unchanged.",
	sundayArchiveDeleteConfirm: "Permanently delete this archive? This cannot be undone. Your current conversation is unaffected.",
	sundayArchiveConfirmDelete: "Confirm deletion",
	sundayArchiveGenerating: "Generating summary…",
	sundayArchiveDigest: "Summary",
	sundayArchiveSummary: "View summary",
	sundayArchiveOriginal: "View original",
	sundayHistoryArchives: "Conversation archives",
	sundayHistoryLoading: "Loading…",
	sundayHistoryEarlier: "Load earlier history",
	sundayHistoryEmpty: "No archived history",
	sundayHistoryBusy: "Sunday is working. Wait or stop the current turn and retry.",
	sundayHistoryRetry: "Retry",
	sundayHistoryUnavailable: "Archive temporarily unavailable",
	sundayCenterProfile: "Edit profile",
	sundayCenterActive: "active",
	sundayCenterInstructions: "Custom instructions",
	sundayCenterInstructionsHint: "Applies only to the personal assistant, not project conversations. Changes take effect next turn.",
	sundayCenterInstructionsPlaceholder: "For example: Keep replies brief and remind me of important matters."
}, Is = [
	{
		value: "zh-CN",
		label: "简体中文"
	},
	{
		value: "zh-TW",
		label: "繁體中文"
	},
	{
		value: "ja",
		label: "日本語"
	},
	{
		value: "en",
		label: "English"
	}
], Ls = /* @__PURE__ */ R("zh-CN"), Rs = 0, zs = /* @__PURE__ */ Ft(Ls), Bs = {
	"zh-CN": Ms,
	"zh-TW": Ns,
	ja: Ps,
	en: Fs
};
function Vs(e) {
	return Is.some((t) => t.value === e);
}
function Hs(e) {
	Rs++, Ls.value = Vs(e) ? e : "zh-CN", typeof document < "u" && (document.documentElement.lang = Ls.value);
}
function Q(e, t = {}) {
	return (Bs[Ls.value][e] ?? Bs["zh-CN"][e] ?? e).replace(/\{(\w+)\}/g, (e, n) => Object.hasOwn(t, n) ? String(t[n]) : e);
}
//#endregion
//#region node_modules/lucide-vue-next/dist/esm/shared/src/utils/hasA11yProp.js
var Us = (e) => {
	for (let t in e) if (t.startsWith("aria-") || t === "role" || t === "title") return !0;
	return !1;
}, Ws = (e) => e === "", Gs = (...e) => e.filter((e, t, n) => !!e && e.trim() !== "" && n.indexOf(e) === t).join(" ").trim(), Ks = (e) => e.replace(/([a-z0-9])([A-Z])/g, "$1-$2").toLowerCase(), qs = (e) => e.replace(/^([A-Z])|[\s-_]+(\w)/g, (e, t, n) => n ? n.toUpperCase() : t.toLowerCase()), Js = (e) => {
	let t = qs(e);
	return t.charAt(0).toUpperCase() + t.slice(1);
}, Ys = {
	xmlns: "http://www.w3.org/2000/svg",
	width: 24,
	height: 24,
	viewBox: "0 0 24 24",
	fill: "none",
	stroke: "currentColor",
	"stroke-width": 2,
	"stroke-linecap": "round",
	"stroke-linejoin": "round"
}, Xs = ({ name: e, iconNode: t, absoluteStrokeWidth: n, "absolute-stroke-width": r, strokeWidth: i, "stroke-width": a, size: o = Ys.width, color: s = Ys.stroke, ...c }, { slots: l }) => Qa("svg", {
	...Ys,
	...c,
	width: o,
	height: o,
	stroke: s,
	"stroke-width": Ws(n) || Ws(r) || n === !0 || r === !0 ? Number(i || a || Ys["stroke-width"]) * 24 / Number(o) : i || a || Ys["stroke-width"],
	class: Gs("lucide", c.class, ...e ? [`lucide-${Ks(Js(e))}-icon`, `lucide-${Ks(e)}`] : ["lucide-icon"]),
	...!l.default && !Us(c) && { "aria-hidden": "true" }
}, [...t.map((e) => Qa(...e)), ...l.default ? [l.default()] : []]), $ = (e, t) => (n, { slots: r, attrs: i }) => Qa(Xs, {
	...i,
	...n,
	iconNode: t,
	name: e
}, r), Zs = $("activity", [["path", {
	d: "M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2",
	key: "169zse"
}]]), Qs = $("arrow-down-to-line", [
	["path", {
		d: "M12 17V3",
		key: "1cwfxf"
	}],
	["path", {
		d: "m6 11 6 6 6-6",
		key: "12ii2o"
	}],
	["path", {
		d: "M19 21H5",
		key: "150jfl"
	}]
]), $s = $("arrow-down", [["path", {
	d: "M12 5v14",
	key: "s699le"
}], ["path", {
	d: "m19 12-7 7-7-7",
	key: "1idqje"
}]]), ec = $("arrow-left-right", [
	["path", {
		d: "M8 3 4 7l4 4",
		key: "9rb6wj"
	}],
	["path", {
		d: "M4 7h16",
		key: "6tx8e3"
	}],
	["path", {
		d: "m16 21 4-4-4-4",
		key: "siv7j2"
	}],
	["path", {
		d: "M20 17H4",
		key: "h6l3hr"
	}]
]), tc = $("arrow-right", [["path", {
	d: "M5 12h14",
	key: "1ays0h"
}], ["path", {
	d: "m12 5 7 7-7 7",
	key: "xquz4c"
}]]), nc = $("arrow-up-right", [["path", {
	d: "M7 7h10v10",
	key: "1tivn9"
}], ["path", {
	d: "M7 17 17 7",
	key: "1vkiza"
}]]), rc = $("arrow-up", [["path", {
	d: "m5 12 7-7 7 7",
	key: "hav0vg"
}], ["path", {
	d: "M12 19V5",
	key: "x0mq9r"
}]]), ic = $("check", [["path", {
	d: "M20 6 9 17l-5-5",
	key: "1gmf2c"
}]]), ac = $("chevron-down", [["path", {
	d: "m6 9 6 6 6-6",
	key: "qrunsl"
}]]), oc = $("chevron-right", [["path", {
	d: "m9 18 6-6-6-6",
	key: "mthhwq"
}]]), sc = $("chevron-up", [["path", {
	d: "m18 15-6-6-6 6",
	key: "153udz"
}]]), cc = $("circle-alert", [
	["circle", {
		cx: "12",
		cy: "12",
		r: "10",
		key: "1mglay"
	}],
	["line", {
		x1: "12",
		x2: "12",
		y1: "8",
		y2: "12",
		key: "1pkeuh"
	}],
	["line", {
		x1: "12",
		x2: "12.01",
		y1: "16",
		y2: "16",
		key: "4dfq90"
	}]
]), lc = $("download", [
	["path", {
		d: "M12 15V3",
		key: "m9g1x1"
	}],
	["path", {
		d: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4",
		key: "ih7n3h"
	}],
	["path", {
		d: "m7 10 5 5 5-5",
		key: "brsn70"
	}]
]), uc = $("eye-off", [
	["path", {
		d: "M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.747 10.747 0 0 1-1.444 2.49",
		key: "ct8e1f"
	}],
	["path", {
		d: "M14.084 14.158a3 3 0 0 1-4.242-4.242",
		key: "151rxh"
	}],
	["path", {
		d: "M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143",
		key: "13bj9a"
	}],
	["path", {
		d: "m2 2 20 20",
		key: "1ooewy"
	}]
]), dc = $("eye", [["path", {
	d: "M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0",
	key: "1nclc0"
}], ["circle", {
	cx: "12",
	cy: "12",
	r: "3",
	key: "1v7zrd"
}]]), fc = $("file-down", [
	["path", {
		d: "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z",
		key: "1oefj6"
	}],
	["path", {
		d: "M14 2v5a1 1 0 0 0 1 1h5",
		key: "wfsgrz"
	}],
	["path", {
		d: "M12 18v-6",
		key: "17g6i2"
	}],
	["path", {
		d: "m9 15 3 3 3-3",
		key: "1npd3o"
	}]
]), pc = $("file-up", [
	["path", {
		d: "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z",
		key: "1oefj6"
	}],
	["path", {
		d: "M14 2v5a1 1 0 0 0 1 1h5",
		key: "wfsgrz"
	}],
	["path", {
		d: "M12 12v6",
		key: "3ahymv"
	}],
	["path", {
		d: "m15 15-3-3-3 3",
		key: "15xj92"
	}]
]), mc = $("file", [["path", {
	d: "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z",
	key: "1oefj6"
}], ["path", {
	d: "M14 2v5a1 1 0 0 0 1 1h5",
	key: "wfsgrz"
}]]), hc = $("folder-open", [["path", {
	d: "m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2",
	key: "usdka0"
}]]), gc = $("gauge", [["path", {
	d: "m12 14 4-4",
	key: "9kzdfg"
}], ["path", {
	d: "M3.34 19a10 10 0 1 1 17.32 0",
	key: "19p75a"
}]]), _c = $("globe", [
	["circle", {
		cx: "12",
		cy: "12",
		r: "10",
		key: "1mglay"
	}],
	["path", {
		d: "M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20",
		key: "13o1zl"
	}],
	["path", {
		d: "M2 12h20",
		key: "9i4pu4"
	}]
]), vc = $("house", [["path", {
	d: "M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8",
	key: "5wwlr5"
}], ["path", {
	d: "M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
	key: "r6nss1"
}]]), yc = $("laptop", [["path", {
	d: "M18 5a2 2 0 0 1 2 2v8.526a2 2 0 0 0 .212.897l1.068 2.127a1 1 0 0 1-.9 1.45H3.62a1 1 0 0 1-.9-1.45l1.068-2.127A2 2 0 0 0 4 15.526V7a2 2 0 0 1 2-2z",
	key: "1pdavp"
}], ["path", {
	d: "M20.054 15.987H3.946",
	key: "14rxg9"
}]]), bc = $("layers", [
	["path", {
		d: "M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z",
		key: "zw3jo"
	}],
	["path", {
		d: "M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12",
		key: "1wduqc"
	}],
	["path", {
		d: "M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17",
		key: "kqbvx6"
	}]
]), xc = $("link", [["path", {
	d: "M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71",
	key: "1cjeqo"
}], ["path", {
	d: "M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71",
	key: "19qd67"
}]]), Sc = $("loader-circle", [["path", {
	d: "M21 12a9 9 0 1 1-6.219-8.56",
	key: "13zald"
}]]), Cc = $("monitor", [
	["rect", {
		width: "20",
		height: "14",
		x: "2",
		y: "3",
		rx: "2",
		key: "48i651"
	}],
	["line", {
		x1: "8",
		x2: "16",
		y1: "21",
		y2: "21",
		key: "1svkeh"
	}],
	["line", {
		x1: "12",
		x2: "12",
		y1: "17",
		y2: "21",
		key: "vw1qmm"
	}]
]), wc = $("network", [
	["rect", {
		x: "16",
		y: "16",
		width: "6",
		height: "6",
		rx: "1",
		key: "4q2zg0"
	}],
	["rect", {
		x: "2",
		y: "16",
		width: "6",
		height: "6",
		rx: "1",
		key: "8cvhb9"
	}],
	["rect", {
		x: "9",
		y: "2",
		width: "6",
		height: "6",
		rx: "1",
		key: "1egb70"
	}],
	["path", {
		d: "M5 16v-3a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v3",
		key: "1jsf9p"
	}],
	["path", {
		d: "M12 12V8",
		key: "2874zd"
	}]
]), Tc = $("pause", [["rect", {
	x: "14",
	y: "3",
	width: "5",
	height: "18",
	rx: "1",
	key: "kaeet6"
}], ["rect", {
	x: "5",
	y: "3",
	width: "5",
	height: "18",
	rx: "1",
	key: "1wsw3u"
}]]), Ec = $("play", [["path", {
	d: "M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z",
	key: "10ikf1"
}]]), Dc = $("plus", [["path", {
	d: "M5 12h14",
	key: "1ays0h"
}], ["path", {
	d: "M12 5v14",
	key: "s699le"
}]]), Oc = $("power", [["path", {
	d: "M12 2v10",
	key: "mnfbl"
}], ["path", {
	d: "M18.4 6.6a9 9 0 1 1-12.77.04",
	key: "obofu9"
}]]), kc = $("refresh-cw", [
	["path", {
		d: "M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8",
		key: "v9h5vc"
	}],
	["path", {
		d: "M21 3v5h-5",
		key: "1q7to0"
	}],
	["path", {
		d: "M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16",
		key: "3uifl3"
	}],
	["path", {
		d: "M8 16H3v5",
		key: "1cv678"
	}]
]), Ac = $("router", [
	["rect", {
		width: "20",
		height: "8",
		x: "2",
		y: "14",
		rx: "2",
		key: "w68u3i"
	}],
	["path", {
		d: "M6.01 18H6",
		key: "19vcac"
	}],
	["path", {
		d: "M10.01 18H10",
		key: "uamcmx"
	}],
	["path", {
		d: "M15 10v4",
		key: "qjz1xs"
	}],
	["path", {
		d: "M17.84 7.17a4 4 0 0 0-5.66 0",
		key: "1rif40"
	}],
	["path", {
		d: "M20.66 4.34a8 8 0 0 0-11.31 0",
		key: "6a5xfq"
	}]
]), jc = $("rss", [
	["path", {
		d: "M4 11a9 9 0 0 1 9 9",
		key: "pv89mb"
	}],
	["path", {
		d: "M4 4a16 16 0 0 1 16 16",
		key: "k0647b"
	}],
	["circle", {
		cx: "5",
		cy: "19",
		r: "1",
		key: "bfqh0e"
	}]
]), Mc = $("search", [["path", {
	d: "m21 21-4.34-4.34",
	key: "14j7rj"
}], ["circle", {
	cx: "11",
	cy: "11",
	r: "8",
	key: "4ej97u"
}]]), Nc = $("settings-2", [
	["path", {
		d: "M14 17H5",
		key: "gfn3mx"
	}],
	["path", {
		d: "M19 7h-9",
		key: "6i9tg"
	}],
	["circle", {
		cx: "17",
		cy: "17",
		r: "3",
		key: "18b49y"
	}],
	["circle", {
		cx: "7",
		cy: "7",
		r: "3",
		key: "dfmy0x"
	}]
]), Pc = $("shield-check", [["path", {
	d: "M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z",
	key: "oel41y"
}], ["path", {
	d: "m9 12 2 2 4-4",
	key: "dzmm74"
}]]), Fc = $("shield-off", [
	["path", {
		d: "m2 2 20 20",
		key: "1ooewy"
	}],
	["path", {
		d: "M5 5a1 1 0 0 0-1 1v7c0 5 3.5 7.5 7.67 8.94a1 1 0 0 0 .67.01c2.35-.82 4.48-1.97 5.9-3.71",
		key: "1jlk70"
	}],
	["path", {
		d: "M9.309 3.652A12.252 12.252 0 0 0 11.24 2.28a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1v7a9.784 9.784 0 0 1-.08 1.264",
		key: "18rp1v"
	}]
]), Ic = $("sliders-horizontal", [
	["path", {
		d: "M10 5H3",
		key: "1qgfaw"
	}],
	["path", {
		d: "M12 19H3",
		key: "yhmn1j"
	}],
	["path", {
		d: "M14 3v4",
		key: "1sua03"
	}],
	["path", {
		d: "M16 17v4",
		key: "1q0r14"
	}],
	["path", {
		d: "M21 12h-9",
		key: "1o4lsq"
	}],
	["path", {
		d: "M21 19h-5",
		key: "1rlt1p"
	}],
	["path", {
		d: "M21 5h-7",
		key: "1oszz2"
	}],
	["path", {
		d: "M8 10v4",
		key: "tgpxqk"
	}],
	["path", {
		d: "M8 12H3",
		key: "a7s4jb"
	}]
]), Lc = $("wifi", [
	["path", {
		d: "M12 20h.01",
		key: "zekei9"
	}],
	["path", {
		d: "M2 8.82a15 15 0 0 1 20 0",
		key: "dnpr2z"
	}],
	["path", {
		d: "M5 12.859a10 10 0 0 1 14 0",
		key: "1x1e6c"
	}],
	["path", {
		d: "M8.5 16.429a5 5 0 0 1 7 0",
		key: "1bycff"
	}]
]), Rc = $("x", [["path", {
	d: "M18 6 6 18",
	key: "1bl5f8"
}], ["path", {
	d: "m6 6 12 12",
	key: "d8bk6v"
}]]), zc = $("zap", [["path", {
	d: "M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z",
	key: "1xq2db"
}]]);
//#endregion
//#region ../src/lamtools_core/plugins/bundled/network-exploration/ui/src/subscriptionJobs.mjs
function Bc(e, t, n, r) {
	let i = /* @__PURE__ */ Gt(null), a = /* @__PURE__ */ R(""), o = /* @__PURE__ */ R(!1), s = /* @__PURE__ */ R(""), c = X(() => i.value?.state === "running"), l, u, d = !1, f = 0, p = !1, m = !1, h = () => r && !d && !e.signal?.aborted && e.visible !== !1;
	function g(e) {
		clearTimeout(l), h() && (l = setTimeout(() => void v(), e ?? (c.value ? 650 : 5e3)));
	}
	function _(e) {
		if (!e || !Object.hasOwn(e, "job")) throw Error("没有收到订阅任务状态");
		let t = i.value, r = e.job;
		i.value = r, a.value = "", o.value = !0, r && r.state !== "running" && (r.id !== t?.id || r.state !== t?.state) && n();
	}
	async function v() {
		if (!h()) return;
		if (p || s.value) {
			m = !0;
			return;
		}
		clearTimeout(l), p = !0;
		let e = f;
		try {
			let n = await t("proxy.subscription_job", { action: "status" });
			!d && e === f && _(n);
		} catch {
			!d && e === f && (a.value = "暂时无法读取订阅任务");
		} finally {
			p = !1;
			let e = m;
			m = !1, g(e ? 0 : void 0);
		}
	}
	async function y(e, n, r, i) {
		if (d || s.value || i) return null;
		let o = ++f;
		s.value = e, a.value = "";
		try {
			let e = await t(n, r);
			return d || o !== f ? null : e?.cancelled ? (g(0), null) : (_(e), e.job);
		} catch {
			return !d && o === f && (a.value = "没有收到订阅操作回执，正在重新读取状态"), null;
		} finally {
			!d && o === f && (s.value = "", g(0));
		}
	}
	return Mr(() => {
		r && (v(), u = e.onVisibilityChange?.(() => {
			h() ? v() : clearTimeout(l);
		}));
	}), Fr(() => {
		d = !0, ++f, clearTimeout(l), u?.();
	}), {
		subscriptionJob: i,
		subscriptionJobError: a,
		subscriptionJobReady: o,
		subscriptionJobRunning: c,
		subscriptionRequest: s,
		refreshSubscriptionJob: v,
		submitSubscription: (e) => y("submit", "proxy.config", e, c.value),
		activateSubscription: (e) => y("submit", "proxy.subscriptions", {
			action: "activate",
			id: e
		}, c.value),
		retrySubscriptionJob: (e) => y("retry", "proxy.subscription_job", {
			action: "retry",
			id: e
		}, i.value?.id !== e || !i.value.can_retry),
		cancelSubscriptionJob: (e) => y("cancel", "proxy.subscription_job", {
			action: "cancel",
			id: e
		}, i.value?.id !== e || !c.value)
	};
}
//#endregion
//#region ../src/lamtools_core/plugins/bundled/network-exploration/ui/src/session.mjs
var Vc = (e) => e?.running === !0 && (e.healthy === !0 || e.healthy == null && e.traffic != null), Hc = (t) => t == null ? "—" : `${e(t)}/s`, Uc = (e) => ({
	active: "下载中",
	waiting: "等待中",
	paused: "已暂停",
	complete: "已完成",
	removed: "已取消",
	error: "下载失败",
	recoverable: "待恢复"
})[e] || "状态未知", Wc = (e) => e ? new Date(e).toLocaleString("zh-CN", {
	month: "2-digit",
	day: "2-digit",
	hour: "2-digit",
	minute: "2-digit"
}) : "刚刚", Gc = (e) => e === "DIRECT" ? "直接连接" : e === "REJECT" ? "阻止连接" : e || "尚未选择线路";
function Kc(e) {
	let n = /* @__PURE__ */ Gt(null), r = /* @__PURE__ */ R(null), i = /* @__PURE__ */ R([]), a = /* @__PURE__ */ R(!1), o = X(() => n.value?.downloads || []), s = /* @__PURE__ */ R(null), c = /* @__PURE__ */ R(!1), l = /* @__PURE__ */ R(""), u = /* @__PURE__ */ R(""), d = /* @__PURE__ */ R(""), f = /* @__PURE__ */ R(""), p = /* @__PURE__ */ R(""), m = !1, h, g = async (t, n = {}) => {
		if (m || e.signal?.aborted) throw Error("页面已关闭");
		let r = await e.rpc(`easynet.${t}`, n);
		if (m || e.signal?.aborted) throw Error("页面已关闭");
		return r;
	};
	async function _(e, t = {}) {
		try {
			return await g(e, t);
		} catch (e) {
			return m || (d.value = e instanceof Error ? e.message : String(e)), null;
		}
	}
	async function v() {
		if (!n.value?.proxy?.running) {
			r.value = null, c.value = !1, l.value = "";
			return;
		}
		return h || (c.value = !0, h = g("proxy.inspect").then((e) => {
			n.value?.proxy?.running && (r.value = e, l.value = "");
		}).catch((e) => {
			!m && n.value?.proxy?.running && (l.value = "无法读取代理节点");
		}).finally(() => {
			h = void 0, c.value = !1;
		}), h);
	}
	async function y() {
		e.compact || (i.value = (await _("interfaces"))?.interfaces || [], a.value = !0);
	}
	async function b() {
		s.value = await _("system.inspect", { kind: "proxy" }) || null;
	}
	async function x() {
		await t.refresh();
	}
	async function S(e, n = {}, r = "") {
		if (u.value) return null;
		u.value = e, d.value = "", f.value = "";
		try {
			let i = await g(e, n);
			if (!i.cancelled && [
				"system.apply",
				"system.restore",
				"accelerator.start",
				"accelerator.stop",
				"proxy.start",
				"proxy.stop"
			].includes(e)) try {
				window.dispatchEvent(new CustomEvent("sunday:easynet-network-changed", { detail: { method: e } }));
			} catch {}
			return f.value = i.cancelled ? "已取消操作" : r, await t.refresh(), i;
		} catch (e) {
			return m || (d.value = e instanceof Error ? e.message : String(e)), null;
		} finally {
			m || (u.value = "");
		}
	}
	let C = Bc(e, g, async () => {
		await t.refresh(), await Promise.all([v(), b()]);
	}, !e.compact && (!e.pageId || ["proxy", "network"].includes(e.pageId)));
	async function w() {
		if (C.subscriptionJobRunning.value) return;
		let e = n.value?.proxy?.running;
		await S(e ? "proxy.stop" : "proxy.start", {}, e ? "已关闭代理，指定代理的下载已暂停" : "") && (await v(), await b());
	}
	let T = X(() => (n.value?.transactions || []).find((e) => e.request?.kind === "proxy" && e.status === "applied")), E = X(() => n.value?.routes ? n.value.routes.automatic === "accelerator" : !!n.value?.accelerator?.running), D = X(() => s.value !== null), O = X(() => E.value && s.value?.enabled === 1 && s.value.server === `127.0.0.1:${n.value.accelerator.port}`);
	async function ee() {
		if (!u.value) {
			if (O.value) {
				d.value = "请先在加速页恢复 Windows 代理";
				return;
			}
			await S(E.value ? "accelerator.stop" : "accelerator.start", {}, E.value ? "已关闭应用内加速" : "已开启应用内加速"), await b();
		}
	}
	async function k() {
		if (!(u.value || !D.value || !E.value)) {
			if (O.value) {
				if (!T.value || T.value.request.server !== s.value.server) {
					d.value = "请在 Windows 设置中管理外部代理";
					return;
				}
				await S("system.restore", { id: T.value.id }, "已恢复原来的系统代理");
			} else {
				if (s.value.enabled || T.value) {
					d.value = "已有系统代理，请先检查当前设置";
					return;
				}
				await S("system.apply", {
					kind: "proxy",
					server: `127.0.0.1:${n.value.accelerator.port}`
				}, "Windows 已使用应用内加速");
			}
			await b();
		}
	}
	async function A(e) {
		!Vc(n.value?.proxy) || C.subscriptionJobRunning.value || await S("proxy.mode", { mode: e }, "连接模式已更新") && await v();
	}
	async function j(e, t) {
		!Vc(n.value?.proxy) || C.subscriptionJobRunning.value || await S("proxy.select", {
			group: e,
			name: t
		}, `已切换到 ${t}`) && await v();
	}
	async function M(e) {
		if (!Vc(n.value?.proxy) || C.subscriptionJobRunning.value) return null;
		let t = await S("proxy.optimize", { group: e });
		return t ? (t.selected ? (f.value = `已自动选择 ${t.selected}${t.delay ? `（${t.delay} ms）` : ""}`, await v()) : f.value = "没有可用线路，已保留当前选择", t) : null;
	}
	async function te(e, t = "basic") {
		let n = e.trim();
		try {
			n.includes("://") && (n = new URL(n).hostname);
		} catch {
			return d.value = "请输入正确的网址或域名", null;
		}
		return S("diagnose", {
			target: n,
			port: 443,
			kind: t
		});
	}
	let N = t.subscribe({
		rpc: e.rpc,
		signal: e.signal,
		visible: () => e.visible !== !1,
		update(e, t) {
			m || (n.value = e, p.value = t || "");
		}
	}), ne = e.onVisibilityChange?.(() => t.visibilityChanged()) || (() => {});
	Ln(() => [
		n.value?.proxy?.running,
		n.value?.proxy?.started_at,
		n.value?.proxy?.healthy
	], (e, t) => {
		t && e.every((e, n) => e === t[n]) || v();
	}, { immediate: !0 }), Mr(async () => {
		await Promise.all([b(), y()]);
	}), Fr(() => {
		m = !0, N(), ne();
	});
	async function re() {
		await Promise.all([
			t.refresh(),
			b(),
			v(),
			y(),
			C.refreshSubscriptionJob()
		]);
	}
	return /* @__PURE__ */ Nt({
		...C,
		state: n,
		proxy: r,
		proxyLoading: c,
		proxyReadError: l,
		interfaces: i,
		interfacesReady: a,
		tasks: o,
		systemProxy: s,
		systemProxyReady: D,
		systemAccelerated: O,
		toggleSystemAcceleration: k,
		accelerated: E,
		ownedProxy: T,
		busy: u,
		error: d,
		notice: f,
		connectionError: p,
		run: S,
		read: _,
		openFile: (t) => e.openFile?.(t),
		pickDirectory: () => e.pickDirectory?.() ?? Promise.resolve(null),
		refresh: re,
		loadProxy: v,
		loadTasks: x,
		loadSystemProxy: b,
		toggleProxy: w,
		toggleAcceleration: ee,
		setMode: A,
		selectNode: j,
		optimizeNode: M,
		diagnose: te
	});
}
//#endregion
//#region src/components/SundayStatusMark.vue?vue&type=script&setup=true&lang.ts
var qc = ["data-sunday-state"], Jc = ["d"];
function Yc(e, t) {
	return "M" + [
		,
		,
		,
		,
	].fill(`${e} ${t}`).join(" ") + "Z";
}
function Xc(e, t, n) {
	return e + Yc(t, n).repeat(2);
}
function Zc(e) {
	return [
		"M20 .4 39.8 17.6 20 36 .2 17.6Z" + e,
		"M.25 19.45 19.34 37.2 19.34 45.6 3.56 29.15Z",
		"M39.75 19.45 20.66 37.2 20.66 45.6 36.44 29.15Z"
	];
}
var Qc = {
	loading: [
		Xc("M20 .4 37.62 10.57 20 20.74 2.38 10.57Z", 20, 10.57),
		"M0 14.7 17.62 24.87 17.62 45.21 0 35.04Z",
		"M40 14.7 22.38 24.87 22.38 45.21 40 35.04Z"
	],
	paused: [
		Xc("M8.5 3.08 25.49 12.89 19.72 22.84 8.5 22.84Z", 15, 15),
		"M8.5 23.16 19.72 23.16 25.49 33.11 8.5 42.92Z",
		"M43 23 25.76 13.04 20.04 23 25.76 32.96Z"
	],
	success: [
		Xc("M20 .4 39.32 11.56 20 22.72 .68 11.56Z", 20, 11.56),
		"M0 12.72 19.32 23.88 19.32 45.98 0 35.03Z",
		"M40 12.72 20.68 23.88 20.68 45.98 40 35.03Z"
	],
	empty: Zc("M20 7.35 32.1 17.86 20 29.1 7.9 17.86Z" + Yc(20, 29.1)),
	error: Zc("M16.6 7.2 23.4 7.2 22.45 20.1 17.55 20.1Z M17.15 23.3 22.85 23.3 22.85 28.9 17.15 28.9Z"),
	notice: Zc("M17.15 7.2 22.85 7.2 22.85 12.8 17.15 12.8Z M17.15 16 22.85 16 22.85 28.9 17.15 28.9Z")
}, $c = /*@__PURE__*/ gr({
	__name: "SundayStatusMark",
	props: {
		kind: { default: "notice" },
		size: { default: 40 }
	},
	setup(e) {
		let t = e, n = /* @__PURE__ */ R();
		return Ln(() => t.kind, async (e) => {
			let r = n.value;
			if (!r?.animate || r.closest(".sunday-motion-preview-reduced")) return;
			let i = window.matchMedia("(prefers-reduced-motion: reduce), (forced-colors: active)");
			if (i.matches) return;
			let a = Array.from(r.querySelectorAll("path")), o = a.map((e) => getComputedStyle(e).opacity);
			if (await vn(), e !== t.kind || !r.isConnected || i.matches) return;
			let s = a.map((e, t) => {
				for (let t of e.getAnimations()) t.id === "sunday-blend" && t.cancel();
				return e.animate([{
					opacity: o[t],
					offset: 0
				}, { offset: 1 }], {
					id: "sunday-blend",
					duration: 240,
					easing: "cubic-bezier(.32,0,.18,1)"
				});
			}), c = () => s.forEach((e) => e.cancel());
			i.addEventListener("change", c, { once: !0 }), Promise.allSettled(s.map((e) => e.finished)).then(() => i.removeEventListener("change", c));
		}), (t, r) => (U(), W("svg", {
			ref_key: "mark",
			ref: n,
			class: "sunday-status-mark",
			"data-sunday-state": e.kind,
			style: ce({ "--status-size": e.size + "px" }),
			viewBox: "0 0 40 46",
			fill: "currentColor",
			"fill-rule": "evenodd",
			"aria-hidden": "true",
			focusable: "false"
		}, [(U(!0), W(H, null, V(Qc[e.kind], (e, t) => (U(), W("path", {
			key: t,
			d: e
		}, null, 8, Jc))), 128))], 12, qc));
	}
}), el = (e, t) => {
	let n = e.__vccOpts || e;
	for (let [e, r] of t) n[e] = r;
	return n;
}, tl = /*#__PURE__*/ el($c, [["__scopeId", "data-v-57e53b77"]]), nl = { class: "sunday-status__text" }, rl = /*#__PURE__*/ el(/* @__PURE__ */ gr({
	__name: "SundayStatus",
	props: {
		kind: {},
		stacked: { type: Boolean }
	},
	setup(e) {
		return (t, n) => (U(), W("span", { class: P(["sunday-status", { "sunday-status--stacked": e.stacked }]) }, [q(tl, {
			kind: e.kind,
			size: e.stacked ? 40 : 18
		}, null, 8, ["kind", "size"]), K("span", nl, [Kr(t.$slots, "default", {}, void 0, !0)])], 2));
	}
}), [["__scopeId", "data-v-670a9dee"]]), il = [
	"disabled",
	"aria-label",
	"title",
	"aria-expanded"
], al = {
	key: 0,
	class: "ui-select-arrow"
}, ol = {
	key: 0,
	class: "ui-select-search-row"
}, sl = [
	"placeholder",
	"aria-label",
	"disabled"
], cl = {
	key: 1,
	role: "status"
}, ll = {
	key: 1,
	class: "ui-select-group-label",
	role: "status"
}, ul = {
	key: 0,
	class: "ui-select-group-label"
}, dl = [
	"disabled",
	"aria-pressed",
	"data-option-id",
	"data-secondary",
	"title",
	"tabindex",
	"onClick"
], fl = ["data-meta"], pl = 8, ml = 6, hl = 96, gl = 40, _l = /*#__PURE__*/ el(/* @__PURE__ */ gr({
	name: "UiSelect",
	__name: "UiSelect",
	props: {
		modelValue: {},
		options: {},
		placeholder: {},
		ariaLabel: {},
		searchPlaceholder: {},
		directory: { type: Boolean },
		inline: { type: Boolean },
		direction: {},
		menuAlign: {},
		menuMinWidth: { default: 280 },
		menuWidth: {},
		menuMaxHeight: { default: 320 },
		hideArrow: { type: Boolean },
		disabled: { type: Boolean }
	},
	emits: ["update:modelValue", "select-match"],
	setup(e, { emit: t }) {
		let n = e, r = t, i = /* @__PURE__ */ R(!1), a = /* @__PURE__ */ R(null), o = /* @__PURE__ */ R(null), s = /* @__PURE__ */ R(null), c = /* @__PURE__ */ R(null), l = /* @__PURE__ */ R(""), u = /* @__PURE__ */ R({
			up: !1,
			alignRight: !1,
			left: 0,
			top: 0,
			bottom: null,
			width: 280,
			maxHeight: 320
		}), d = /* @__PURE__ */ R(0), f = /* @__PURE__ */ R(!1), p = /* @__PURE__ */ R({}), m = [
			"--settings-control-solid",
			"--settings-control-text",
			"--ui-select-layer"
		];
		function h() {
			let e = o.value;
			if (!e || typeof getComputedStyle != "function") return {};
			let t = getComputedStyle(e), n = {};
			for (let e of m) {
				let r = t.getPropertyValue(e).trim();
				r && (n[e] = r);
			}
			return n;
		}
		function g() {
			let e = s.value?.offsetHeight ?? 0;
			return e > 0 ? e : n.menuMaxHeight;
		}
		function _(e) {
			let t = o.value?.getBoundingClientRect(), r = window.innerWidth, i = window.innerHeight, a = t ?? {
				left: 0,
				right: 0,
				top: 0,
				bottom: 0,
				width: 0
			}, s = Math.max(120, r - pl * 2), c = Math.min(n.menuWidth ?? Math.max(n.menuMinWidth, a.width), s), l = i - a.bottom - ml - pl, u = a.top - ml - pl, d = n.direction === "up";
			if (!(d ? u >= e : l >= e)) {
				let e = u > l;
				(d ? !e : e) && (d = !d);
			}
			let f = Math.max(hl, Math.min(n.menuMaxHeight, d ? u : l)), p = n.menuAlign === "right" || !n.menuAlign && a.left + c > r - pl, m = p ? a.right - c : a.left;
			return {
				up: d,
				alignRight: p,
				left: Math.min(Math.max(pl, m), Math.max(pl, r - pl - c)),
				top: d ? null : a.bottom + ml,
				bottom: d ? i - a.top + ml : null,
				width: c,
				maxHeight: f
			};
		}
		let v = X(() => {
			let e = u.value;
			return {
				left: `${e.left}px`,
				top: e.top === null ? "auto" : `${e.top}px`,
				bottom: e.bottom === null ? "auto" : `${e.bottom}px`,
				width: `${e.width}px`,
				maxHeight: `${e.maxHeight}px`,
				visibility: f.value ? "visible" : "hidden",
				...p.value
			};
		});
		function y() {
			i.value && (u.value = _(d.value));
		}
		function b() {
			window.addEventListener("resize", y), document.addEventListener("scroll", y, !0);
		}
		function x() {
			window.removeEventListener("resize", y), document.removeEventListener("scroll", y, !0);
		}
		async function S() {
			if (l.value = "", p.value = h(), d.value = n.menuMaxHeight, f.value = !1, u.value = _(n.menuMaxHeight), i.value = !0, b(), await vn(), i.value && (d.value = g(), u.value = _(d.value), f.value = !0, await vn(), i.value)) {
				let e = M(), t = n.directory ? void 0 : e.find((e) => e.classList.contains("active"));
				(c.value || t || e[0])?.focus();
			}
		}
		function C() {
			i.value = !1, f.value = !1, x();
		}
		Ln(() => n.disabled, (e) => {
			e && i.value && C();
		}, { flush: "sync" }), Ln(() => n.options, () => {
			if (!i.value) return;
			let e = document.activeElement instanceof HTMLButtonElement && s.value?.contains(document.activeElement) ? document.activeElement : null;
			vn(() => {
				i.value && (d.value = g(), u.value = _(d.value), e && (!e.isConnected || e.disabled) && (document.activeElement === e || document.activeElement === document.body) && (M()[0] || c.value || o.value)?.focus());
			});
		}, { deep: !0 });
		let w = X(() => {
			let e = n.options.find((e) => e.value === n.modelValue);
			return e?.selectedLabel || e?.label?.replace(/^\s*-\s*/, "") || n.placeholder || Q("未指定");
		}), T = X(() => ({
			open: i.value,
			"ui-select--inline": n.inline,
			"ui-select--up": u.value.up,
			"ui-select--right": n.menuAlign === "right" || !n.menuAlign && u.value.alignRight
		})), E = X(() => {
			let e = n.searchPlaceholder ? l.value.trim().toLowerCase().split(/\s+/).filter(Boolean) : [];
			if (!e.length) return n.options;
			let t = [], r = [];
			for (let i of n.options) {
				let n = i.keywords || [i.label, i.value].join(" ").toLowerCase();
				if (e.every((e) => n.includes(e))) t.push(i);
				else {
					let t = i.matchDetail?.(e);
					t && r.push({
						...i,
						secondary: t,
						match: t
					});
				}
			}
			if (!n.directory) return t;
			let i = e.join(" "), a = (e) => [
				e.label,
				e.value,
				e.match
			].some((e) => e?.toLowerCase() === i), o = (e, t) => Number(a(t)) - Number(a(e));
			return t.sort(o).concat(r.sort(o));
		}), D = X(() => E.value.filter((e) => !e.utility).length), O = /* @__PURE__ */ R(gl);
		Ln([
			l,
			i,
			() => n.inline,
			() => n.options
		], () => {
			n.directory && (O.value = gl, s.value && (s.value.scrollTop = 0));
		}), Ln(() => n.inline, () => {
			i.value && C();
		});
		function ee() {
			let e = s.value;
			n.directory && e && O.value < E.value.length && e.scrollTop + e.clientHeight >= e.scrollHeight - 80 && (O.value += gl);
		}
		async function k() {
			let e = M().length;
			O.value += gl, await vn(), M()[e]?.focus();
		}
		let A = X(() => {
			let e = [], t = /* @__PURE__ */ new Map();
			for (let r of n.directory ? E.value.slice(0, O.value) : E.value) {
				let i = n.directory && l.value.trim() ? "" : r.group || "", a = t.get(i);
				a === void 0 && (a = e.length, t.set(i, a), e.push({
					group: i,
					options: []
				})), e[a].options.push(r);
			}
			return e;
		});
		function j() {
			n.disabled || (i.value ? C() : S());
		}
		function M() {
			return Array.from(s.value?.querySelectorAll(".ui-select-option:not(:disabled)") ?? []);
		}
		function te(e) {
			if (e.isComposing) return;
			if (e.key === "Tab") {
				if (n.inline) return;
				o.value?.focus(), C();
				return;
			}
			if (e.key === "Escape") {
				if (n.inline && !l.value) return;
				n.inline && (l.value = "", c.value?.focus()), e.preventDefault(), e.stopPropagation(), C(), o.value?.focus();
				return;
			}
			let t = e.target === c.value;
			if (t && e.key === "Enter") {
				e.preventDefault(), n.directory && M()[0]?.click();
				return;
			}
			if (t && e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
			let r = M();
			if (!r.length) return;
			let i = r.indexOf(document.activeElement), a;
			if (e.key === "ArrowDown") a = (i + 1) % r.length;
			else if (e.key === "ArrowUp" && i === 0 && c.value) {
				e.preventDefault(), c.value.focus();
				return;
			} else if (e.key === "ArrowUp") a = (i <= 0 ? r.length : i) - 1;
			else if (e.key === "Home") a = 0;
			else if (e.key === "End") a = r.length - 1;
			else return;
			e.preventDefault(), r[a]?.focus();
		}
		function N(e) {
			n.disabled || e.disabled || (r("update:modelValue", e.value), e.match && r("select-match", e.match), !n.inline && (C(), o.value?.focus()));
		}
		function ne(e) {
			let t = e.target;
			t && (a.value?.contains(t) || s.value?.contains(t) || C());
		}
		return Mr(() => {
			document.addEventListener("pointerdown", ne);
		}), Ir(() => {
			document.removeEventListener("pointerdown", ne), x();
		}), (t, n) => (U(), W("div", {
			ref_key: "root",
			ref: a,
			class: P(["ui-select", T.value])
		}, [e.inline ? Y("", !0) : (U(), W("button", {
			key: 0,
			ref_key: "triggerEl",
			ref: o,
			class: P(["ui-select-trigger", { "has-choices": e.options.some((e) => !e.disabled) }]),
			type: "button",
			disabled: e.disabled,
			"aria-label": e.ariaLabel || z(Q)("当前选择：{0}", { 0: w.value }),
			title: e.directory ? w.value : void 0,
			"aria-expanded": i.value,
			onClick: j,
			onKeydown: [n[0] ||= Ts((e) => i.value && te(e), ["esc"]), n[1] ||= Ts((e) => i.value && C(), ["tab"])]
		}, [K("span", null, F(w.value), 1), e.hideArrow ? Y("", !0) : (U(), W("span", al))], 42, il)), (U(), G(Qn, {
			to: "body",
			disabled: e.inline
		}, [q(mo, {
			name: "sunday-motion-fade",
			onBeforeLeave: n[3] ||= (e) => e.setAttribute("inert", "")
		}, {
			default: An(() => [i.value || e.inline ? (U(), W("div", {
				key: 0,
				ref_key: "menuEl",
				ref: s,
				class: P(["ui-select-menu sunday-motion-popover", {
					"ui-select-menu--up": u.value.up,
					"ui-select-menu--search": e.searchPlaceholder,
					"ui-select-menu--inline": e.inline,
					"ui-select-menu--directory": e.directory
				}]),
				style: ce(e.inline ? void 0 : v.value),
				onScroll: ee,
				onKeydown: te
			}, [
				e.searchPlaceholder ? (U(), W("div", ol, [
					e.directory ? (U(), G(z(Mc), {
						key: 0,
						size: 15,
						"aria-hidden": "true"
					})) : Y("", !0),
					B(K("input", {
						ref_key: "searchEl",
						ref: c,
						"onUpdate:modelValue": n[2] ||= (e) => l.value = e,
						class: "ui-select-search",
						type: "search",
						placeholder: e.searchPlaceholder,
						"aria-label": e.searchPlaceholder,
						autocomplete: "off",
						disabled: e.disabled
					}, null, 8, sl), [[Z, l.value]]),
					e.directory && D.value ? (U(), W("span", cl, F(D.value), 1)) : Y("", !0)
				])) : Y("", !0),
				e.searchPlaceholder && !E.value.length ? (U(), W("div", ll, [q(rl, { kind: "empty" }, {
					default: An(() => [J(F(z(Q)("无匹配结果")), 1)]),
					_: 1
				})])) : Y("", !0),
				(U(!0), W(H, null, V(A.value, (t) => (U(), W("div", {
					key: t.group || "default",
					class: "ui-select-group"
				}, [t.group ? (U(), W("div", ul, F(t.group), 1)) : Y("", !0), (U(!0), W(H, null, V(t.options, (t) => (U(), W("button", {
					key: t.value,
					class: P(["ui-select-option", {
						active: t.selected ?? t.value === e.modelValue,
						"active-accent": t.activeAccent,
						"separator-before": t.separatorBefore,
						disabled: t.disabled
					}]),
					type: "button",
					disabled: e.disabled || t.disabled,
					"aria-pressed": e.directory ? t.value === e.modelValue : t.selected ?? t.value === e.modelValue,
					"data-option-id": e.directory ? t.value : void 0,
					"data-secondary": t.secondary,
					title: e.directory ? [t.label, t.secondary].filter(Boolean).join(" · ") : void 0,
					tabindex: e.directory ? -1 : void 0,
					onClick: (e) => N(t)
				}, [e.directory ? (U(), W("span", {
					key: 0,
					class: "ui-select-caption",
					"data-meta": t.meta
				}, [K("span", null, F(t.label), 1)], 8, fl)) : (U(), W(H, { key: 1 }, [J(F(t.label), 1)], 64))], 10, dl))), 128))]))), 128)),
				e.directory && O.value < E.value.length ? (U(), W("button", {
					key: 2,
					type: "button",
					class: "ui-select-more",
					onClick: k
				}, F(z(Q)("显示更多")), 1)) : Y("", !0)
			], 38)) : Y("", !0)]),
			_: 1
		})], 8, ["disabled"]))], 2));
	}
}), [["__scopeId", "data-v-e3f8f9f0"]]), vl = [
	"checked",
	"disabled",
	"aria-label"
], yl = {
	class: "sunday-switch__track",
	"aria-hidden": "true"
}, bl = { class: "sunday-switch__thumb" }, xl = {
	key: 0,
	class: "sunday-switch__label"
}, Sl = /* @__PURE__ */ gr({
	name: "SundaySwitch",
	__name: "SundaySwitch",
	props: /*@__PURE__*/ $r({
		disabled: {
			type: Boolean,
			default: !1
		},
		label: {},
		size: { default: "md" }
	}, {
		modelValue: {
			type: Boolean,
			default: !1
		},
		modelModifiers: {}
	}),
	emits: ["update:modelValue"],
	setup(e) {
		let t = yi(e, "modelValue");
		function n(e) {
			let n = e.target;
			t.value = n.checked, vn(() => {
				n.checked = t.value;
			});
		}
		return (r, i) => (U(), W("label", { class: P(["sunday-switch", { "sunday-switch--sm": e.size === "sm" }]) }, [
			K("input", {
				class: "sunday-switch__input",
				type: "checkbox",
				role: "switch",
				checked: t.value,
				disabled: e.disabled,
				"aria-label": e.label,
				onChange: n
			}, null, 40, vl),
			K("span", yl, [K("span", bl, [Kr(r.$slots, "thumb")])]),
			r.$slots.default ? (U(), W("span", xl, [Kr(r.$slots, "default")])) : Y("", !0)
		], 2));
	}
}), Cl = { class: "nx2-page nx2-home" }, wl = {
	class: "en-path",
	"aria-label": "当前线路"
}, Tl = { class: "nx2-stations" }, El = {
	class: "nx2-station",
	"data-home-block": "acceleration"
}, Dl = { class: "nx2-station-top" }, Ol = { class: "nx2-station-state" }, kl = {
	class: "nx2-station",
	"data-home-block": "proxy"
}, Al = { class: "nx2-station-top" }, jl = {
	key: 0,
	class: "nx2-station-select"
}, Ml = {
	key: 1,
	class: "nx2-station-state"
}, Nl = {
	key: 2,
	class: "nx2-station-state"
}, Pl = {
	class: "nx2-station",
	"data-home-block": "transfer"
}, Fl = { class: "nx2-station-icon" }, Il = ["disabled"], Ll = { class: "nx2-station-foot" }, Rl = ["title"], zl = {
	key: 0,
	class: "nx2-group"
}, Bl = { class: "nx2-group-head" }, Vl = { class: "nx2-row-hint" }, Hl = { class: "nx2-rows" }, Ul = ["title"], Wl = {
	key: 0,
	class: "nx2-row-hint"
}, Gl = {
	key: 2,
	class: "nx2-mini-track"
}, Kl = { class: "nx2-group" }, ql = { class: "nx2-group-head" }, Jl = {
	class: "nx2-rows",
	"data-network-strip": ""
}, Yl = { class: "nx2-row nx2-row--cols" }, Xl = { class: "nx2-row-label" }, Zl = { class: "nx2-row-value" }, Ql = { class: "nx2-row-hint nx2-mono" }, $l = { class: "nx2-row nx2-row--cols" }, eu = { class: "nx2-row-label" }, tu = { class: "nx2-row-value nx2-mono" }, nu = { class: "nx2-row-hint" }, ru = {
	__name: "HomeView",
	props: { session: Object },
	emits: ["navigate"],
	setup(e, { emit: t }) {
		let n = e, r = t, i = /* @__PURE__ */ R(""), a = X(() => !!n.session.accelerated), o = X(() => !!n.session.state?.proxy?.running), s = X(() => !n.session.connectionError && Vc(n.session.state?.proxy)), c = X(() => !!n.session.state?.proxy?.config_saved), l = X(() => ({
			accelerator: "本机加速",
			proxy: "订阅代理",
			system: "系统代理",
			general: "通用代理",
			direct: "直接连接"
		})[n.session.state?.routes?.automatic] || "由系统选择"), u = X(() => n.session.state?.download_default || "读取中"), d = X(() => Object.entries(n.session.proxy?.proxies || {}).filter(([e, t]) => e !== "GLOBAL" && Array.isArray(t.all) && t.type === "Selector")), f = X(() => d.value[0] || null), p = X(() => f.value?.[1]?.all || []), m = X(() => f.value?.[1]?.now || ""), h = X(() => p.value.map((e) => ({
			value: e,
			label: Gc(e)
		}))), g = X(() => Number(n.session.proxy?.proxies?.[m.value]?.history?.at(-1)?.delay || 0));
		async function _(e) {
			!e || !f.value || e === m.value || await n.session.selectNode(f.value[0], e);
		}
		let v = X(() => n.session.tasks || []), y = X(() => v.value.filter((e) => !["complete", "removed"].includes(e.status))), b = X(() => y.value.slice(0, 3)), x = X(() => v.value.reduce((e, t) => e + (Number(t.downloadSpeed) || 0), 0)), S = X(() => (n.session.interfaces || [])[0] || null), C = X(() => (S.value?.ipv4 || [])[0] || ""), w = X(() => (S.value?.gateway || [])[0] || ""), T = X(() => S.value ? C.value ? w.value ? {
			text: "已连接",
			tone: "ok"
		} : {
			text: "没有默认网关",
			tone: "warn"
		} : {
			text: "没有拿到地址",
			tone: "warn"
		} : {
			text: n.session.interfacesReady ? "未检测到网卡" : "正在读取网卡",
			tone: ""
		}), E = X(() => (n.session.state?.reports || []).at(-1) || null), D = {
			waiting: "等待中",
			paused: "已暂停",
			recoverable: "待恢复",
			error: "下载失败",
			removed: "已取消",
			complete: "已完成"
		};
		function O(e) {
			return D[e] || "下载中";
		}
		function ee(e) {
			return Math.min(100, Number(e.completedLength || 0) / Math.max(1, Number(e.totalLength || 0)) * 100);
		}
		async function k() {
			let e = i.value.trim(), t = await n.session.run("transfer.add", { url: e }, "已添加下载任务");
			!t || t.cancelled || (i.value = "", await n.session.loadTasks());
		}
		async function A() {
			await n.session.toggleAcceleration();
		}
		function j() {
			if (!c.value) {
				r("navigate", "proxy");
				return;
			}
			n.session.toggleProxy();
		}
		return (t, n) => (U(), W("div", Cl, [
			K("section", wl, [
				K("div", null, [n[7] ||= K("span", null, "自动下载", -1), K("strong", null, F(l.value), 1)]),
				K("div", null, [n[8] ||= K("span", null, "指定代理", -1), K("strong", null, F(e.session.connectionError ? "状态未知" : s.value ? "可用" : o.value ? "代理未就绪" : "等待开启"), 1)]),
				K("div", null, [n[9] ||= K("span", null, "Windows 代理", -1), K("strong", null, F(e.session.systemProxyReady ? e.session.systemAccelerated ? "使用加速" : e.session.systemProxy?.enabled ? "其他代理" : "未开启" : "未知"), 1)])
			]),
			K("div", Tl, [K("section", El, [K("div", Dl, [
				K("span", { class: P(["nx2-station-icon", { "is-on": a.value }]) }, [q(z(zc), {
					size: 18,
					"stroke-width": 1.8
				})], 2),
				K("button", {
					class: "en-link",
					onClick: n[0] ||= (e) => r("navigate", "acceleration")
				}, [n[10] ||= J("应用内加速", -1), q(z(oc), { size: 15 })]),
				q(Sl, {
					"data-acceleration": "",
					label: "本机加速",
					"model-value": a.value,
					disabled: !!e.session.busy,
					"onUpdate:modelValue": A
				}, null, 8, ["model-value", "disabled"])
			]), K("p", Ol, [J(F(a.value ? "已开启" : "未开启"), 1), s.value ? (U(), W(H, { key: 0 }, [J(" · 代理可用")], 64)) : Y("", !0)])]), K("section", kl, [
				K("div", Al, [
					K("span", { class: P(["nx2-station-icon", { "is-on": o.value }]) }, [q(z(_c), {
						size: 18,
						"stroke-width": 1.8
					})], 2),
					K("button", {
						class: "en-link",
						onClick: n[1] ||= (e) => r("navigate", "proxy")
					}, [n[11] ||= J("代理与线路", -1), q(z(oc), { size: 15 })]),
					c.value ? (U(), G(Sl, {
						key: 0,
						"data-home-proxy": "",
						label: "代理连接",
						"model-value": o.value,
						disabled: !!e.session.busy,
						"onUpdate:modelValue": j
					}, null, 8, ["model-value", "disabled"])) : (U(), W("button", {
						key: 1,
						class: "btn en-action btn--primary",
						"data-home-proxy": "",
						onClick: n[2] ||= (e) => r("navigate", "proxy")
					}, [q(z(Dc), { size: 13 }), n[12] ||= J("添加订阅 ", -1)]))
				]),
				c.value && p.value.length ? (U(), W("div", jl, [q(_l, {
					"model-value": m.value,
					options: h.value,
					disabled: !!e.session.busy || !s.value,
					"aria-label": "选择线路",
					"data-home-node": "",
					"menu-min-width": 200,
					"onUpdate:modelValue": _
				}, null, 8, [
					"model-value",
					"options",
					"disabled"
				])])) : c.value ? (U(), W("p", Ml, "开启后加载线路")) : Y("", !0),
				s.value && g.value ? (U(), W("p", Nl, "所选节点 " + F(g.value) + " ms", 1)) : Y("", !0)
			])]),
			K("section", Pl, [K("form", {
				class: "nx2-station-download",
				"data-home-download": "",
				onSubmit: Cs(k, ["prevent"])
			}, [
				K("span", Fl, [q(z(lc), {
					size: 18,
					"stroke-width": 1.8
				})]),
				B(K("input", {
					"onUpdate:modelValue": n[3] ||= (e) => i.value = e,
					class: "nx2-input nx2-input--lg",
					"aria-label": "下载链接",
					placeholder: "粘贴下载链接",
					required: ""
				}, null, 512), [[Z, i.value]]),
				K("button", {
					class: "btn en-action btn--primary en-action--large",
					"aria-label": "开始下载",
					"data-home-download-submit": "",
					disabled: !!e.session.busy || !i.value.trim()
				}, [q(z(lc), {
					size: 16,
					"stroke-width": 2
				})], 8, Il)
			], 32), K("div", Ll, [K("span", {
				class: "nx2-row-hint nx2-ellipsis",
				title: u.value
			}, "保存到 " + F(u.value), 9, Rl), K("button", {
				class: "nx2-link",
				"data-home-open": "transfer",
				onClick: n[4] ||= (e) => r("navigate", "transfer")
			}, [
				n[13] ||= J(" 全部任务", -1),
				y.value.length ? (U(), W(H, { key: 0 }, [J("（" + F(y.value.length) + "）", 1)], 64)) : Y("", !0),
				q(z(oc), { size: 12 })
			])])]),
			b.value.length ? (U(), W("section", zl, [K("header", Bl, [n[14] ||= K("h2", null, "下载队列", -1), K("span", Vl, F(z(Hc)(x.value)), 1)]), K("div", Hl, [(U(!0), W(H, null, V(b.value, (e) => (U(), W("div", {
				key: e.gid,
				class: "nx2-row nx2-row--task"
			}, [
				K("span", {
					class: "nx2-row-value nx2-ellipsis",
					title: e.filename
				}, F(e.filename), 9, Ul),
				e.status === "active" ? (U(), W("span", Wl, F(z(Hc)(e.downloadSpeed)), 1)) : (U(), W("span", {
					key: 1,
					class: P(["nx2-tag", { "is-bad": e.status === "error" }])
				}, F(O(e.status)), 3)),
				Number(e.totalLength) > 0 ? (U(), W("span", Gl, [K("span", { style: ce({ width: `${ee(e)}%` }) }, null, 4)])) : Y("", !0)
			]))), 128))])])) : Y("", !0),
			K("section", Kl, [K("header", ql, [
				n[16] ||= K("h2", null, "网络", -1),
				K("span", { class: P(["nx2-tag", `is-${T.value.tone}`]) }, F(T.value.text), 3),
				K("button", {
					class: "nx2-link",
					"data-home-diagnose": "",
					onClick: n[5] ||= (e) => r("navigate", "diagnose")
				}, [n[15] ||= J("检查网络", -1), q(z(oc), { size: 12 })])
			]), K("div", Jl, [K("div", Yl, [
				K("span", Xl, [q(z(Lc), {
					size: 12,
					"stroke-width": 1.9
				}), n[17] ||= J("连接", -1)]),
				K("span", Zl, F(S.value?.name || (e.session.interfacesReady ? "暂无连接" : "读取中")), 1),
				K("span", Ql, F(C.value || "无地址"), 1)
			]), K("div", $l, [
				K("span", eu, [q(z(Ac), {
					size: 12,
					"stroke-width": 1.9
				}), n[18] ||= J("网关", -1)]),
				K("span", tu, F(w.value || "没有默认网关"), 1),
				K("span", nu, F(E.value ? E.value.failures > 0 ? "上次检查有未通过项" : "上次检查通过" : "还没检查过"), 1)
			])])]),
			K("button", {
				class: "btn en-action btn--ghost nx2-wide",
				"data-home-open": "devices",
				onClick: n[6] ||= (e) => r("navigate", "devices")
			}, [n[19] ||= J(" 我的设备", -1), q(z(oc), { size: 13 })])
		]));
	}
}, iu = ["data-gid", "data-state"], au = {
	class: "download-join__icon",
	"aria-hidden": "true"
}, ou = { class: "download-join__copy" }, su = { role: "status" }, cu = ["title"], lu = /* @__PURE__ */ gr({
	__name: "DownloadJoinReceipt",
	props: {
		task: {},
		canOpen: { type: Boolean }
	},
	emits: ["open"],
	setup(e, { emit: t }) {
		let n = e, r = t, i = X(() => ({
			active: Q("正在下载"),
			paused: Q("下载已暂停"),
			recoverable: Q("可继续下载"),
			complete: Q("下载完成"),
			error: Q("下载失败"),
			removed: Q("下载已取消")
		})[n.task.status || ""] || Q("已加入下载")), a = X(() => n.task.status === "error" ? cc : n.task.status === "active" ? Qs : n.task.status === "paused" ? Tc : ic);
		return (t, n) => (U(), W("div", {
			class: "download-join",
			"data-download-join": "",
			"data-gid": e.task.gid,
			"data-state": e.task.status
		}, [
			K("span", au, [(U(), G(Ur(a.value), { size: 16 }))]),
			K("div", ou, [K("strong", su, F(i.value), 1), e.task.filename ? (U(), W("span", {
				key: 0,
				class: "download-join__name",
				title: e.task.filename
			}, F(e.task.filename), 9, cu)) : Y("", !0)]),
			e.canOpen ? (U(), W("button", {
				key: 0,
				class: "btn btn--secondary download-join__action",
				type: "button",
				onClick: n[0] ||= (t) => r("open", e.task.gid)
			}, [J(F(z(Q)("查看下载")), 1), q(z(tc), {
				size: 14,
				"aria-hidden": "true"
			})])) : Y("", !0)
		], 8, iu));
	}
});
//#endregion
//#region src/transfer/downloadHandoff.ts
function uu(e) {
	if (!e || typeof e != "object") return null;
	let t = e;
	return t.cancelled === !0 || typeof t.gid != "string" || !t.gid.trim() ? null : {
		gid: t.gid,
		filename: typeof t.filename == "string" ? t.filename : void 0,
		status: typeof t.status == "string" ? t.status : void 0,
		...typeof t.completedBytes == "number" ? { completedBytes: t.completedBytes } : {},
		...typeof t.totalBytes == "number" ? { totalBytes: t.totalBytes } : {},
		...typeof t.bytesPerSecond == "number" ? { bytesPerSecond: t.bytesPerSecond } : {}
	};
}
//#endregion
//#region src/composables/radioGroupKeyboard.ts
function du(e) {
	fu(e, "radio");
}
function fu(e, t, n = !0) {
	let r = e.currentTarget, i = e.target;
	if (!(r instanceof HTMLElement) || !(i instanceof Element)) return;
	let a = i.closest(`button[role="${t}"]`);
	if (!a || !r.contains(a)) return;
	let o = i.closest("[role=\"button\"], a, input, select, textarea, button");
	if (o && o !== a && a.contains(o)) return;
	let s = Array.from(r.querySelectorAll(`button[role="${t}"]:not(:disabled)`)), c = s.indexOf(a);
	if (c < 0 || !s.length) return;
	let l;
	if (e.key === "ArrowRight" || e.key === "ArrowDown") l = (c + 1) % s.length;
	else if (e.key === "ArrowLeft" || e.key === "ArrowUp") l = (c + s.length - 1) % s.length;
	else if (e.key === "Home") l = 0;
	else if (e.key === "End") l = s.length - 1;
	else return;
	e.preventDefault();
	let u = s[l];
	u.focus(), n && u.click();
}
//#endregion
//#region src/components/SundaySegmented.vue?vue&type=script&setup=true&lang.ts
var pu = ["aria-label", "aria-disabled"], mu = [
	"disabled",
	"aria-checked",
	"tabindex",
	"onClick"
], hu = /* @__PURE__ */ gr({
	name: "SundaySegmented",
	__name: "SundaySegmented",
	props: {
		modelValue: {},
		options: {},
		label: {},
		disabled: { type: Boolean }
	},
	emits: ["update:modelValue"],
	setup(e, { emit: t }) {
		let n = e, r = t, i = /* @__PURE__ */ R(null), a = /* @__PURE__ */ R(null), o = X(() => n.options.some((e) => e.value === n.modelValue)), s = X(() => o.value ? n.modelValue : n.options[0]?.value), c = null, l = 0;
		function u() {
			let e = i.value, t = a.value;
			if (!e || !t) return;
			let n = e.querySelector("[role=\"radio\"][aria-checked=\"true\"]");
			if (!n) return;
			let r = e.getBoundingClientRect(), o = n.getBoundingClientRect();
			if (!o.width) return;
			let s = o.left - r.left - e.clientLeft;
			t.style.width = `${o.width}px`, t.style.transform = `translateX(${s}px)`;
		}
		function d() {
			l = requestAnimationFrame(() => {
				u(), i.value?.setAttribute("data-ready", "true");
			});
		}
		function f(e) {
			let t = i.value;
			if (!t) return;
			let r = n.options.findIndex((t) => t.value === e);
			t.querySelectorAll("[role=\"radio\"]")[r]?.focus();
		}
		function p(e) {
			n.disabled || (e !== n.modelValue && r("update:modelValue", e), vn(() => {
				u(), f(e);
			}));
		}
		return Mr(() => {
			u(), d(), "ResizeObserver" in window && (c = new ResizeObserver(() => u()), i.value && c.observe(i.value)), typeof document < "u" && document.fonts?.ready && document.fonts.ready.then(() => u());
		}), Fr(() => {
			c?.disconnect(), cancelAnimationFrame(l);
		}), Ln(() => [n.modelValue, ...n.options.flatMap((e) => [e.value, e.label])], () => {
			vn(() => u());
		}), (t, n) => (U(), W("div", {
			ref_key: "rootEl",
			ref: i,
			class: "sunday-segmented",
			role: "radiogroup",
			"aria-label": e.label,
			"aria-disabled": e.disabled || void 0,
			onKeydown: n[0] ||= (t) => !e.disabled && z(du)(t)
		}, [B(K("span", {
			ref_key: "indicatorEl",
			ref: a,
			class: "sunday-segmented__indicator",
			"aria-hidden": "true"
		}, null, 512), [[Mo, o.value]]), (U(!0), W(H, null, V(e.options, (t) => (U(), W("button", {
			key: t.value,
			class: "sunday-segmented__item",
			type: "button",
			role: "radio",
			disabled: e.disabled,
			"aria-checked": t.value === e.modelValue,
			tabindex: t.value === s.value ? 0 : -1,
			onClick: (e) => p(t.value)
		}, F(t.label), 9, mu))), 128))], 40, pu));
	}
}), gu = ["aria-label"], _u = { class: "download-section__heading" }, vu = { class: "download-section__hint" }, yu = [
	"aria-label",
	"title",
	"aria-expanded"
], bu = {
	key: 0,
	class: "download-options",
	"data-download-settings": ""
}, xu = { class: "nx2-form-grid" }, Su = { class: "nx2-form-actions" }, Cu = ["disabled"], wu = { class: "download-composer__line" }, Tu = [
	"onKeydown",
	"placeholder",
	"aria-label"
], Eu = ["disabled"], Du = { class: "download-composer__footer" }, Ou = { class: "download-destination" }, ku = ["title"], Au = ["aria-expanded"], ju = {
	key: 0,
	class: "nx2-dir-editor download-options"
}, Mu = ["aria-label"], Nu = ["disabled"], Pu = ["disabled"], Fu = ["disabled"], Iu = {
	key: 1,
	class: "nx2-form-grid download-options"
}, Lu = ["onKeydown", "placeholder"], Ru = ["onKeydown", "placeholder"], zu = { class: "download-file-toolbar" }, Bu = { class: "download-throughput" }, Vu = [
	"data-task",
	"data-stage",
	"title",
	"onDblclick"
], Hu = { class: "download-row__icon" }, Uu = { class: "download-row__body" }, Wu = { class: "download-row__title" }, Gu = ["title"], Ku = {
	key: 0,
	class: "download-row__version"
}, qu = { class: "download-row__meta" }, Ju = { key: 0 }, Yu = { key: 1 }, Xu = {
	key: 0,
	class: "download-row__progress"
}, Zu = [
	"value",
	"max",
	"aria-label"
], Qu = { key: 0 }, $u = {
	key: 1,
	"data-task-error": "",
	class: "download-error",
	role: "alert"
}, ed = ["title"], td = { class: "download-row__actions" }, nd = [
	"aria-label",
	"title",
	"disabled",
	"onClick"
], rd = [
	"aria-label",
	"title",
	"disabled",
	"onClick"
], id = ["disabled", "onClick"], ad = ["onClick"], od = [
	"aria-label",
	"title",
	"disabled",
	"onClick"
], sd = [
	"aria-label",
	"title",
	"aria-expanded",
	"onClick"
], cd = {
	key: 0,
	class: "download-row__expanded"
}, ld = { class: "download-detail-path" }, ud = {
	key: 0,
	class: "download-detail-controls"
}, dd = { key: 0 }, fd = ["disabled", "onClick"], pd = ["onClick"], md = {
	key: 0,
	class: "download-empty",
	role: "status"
}, hd = {
	__name: "TransferView",
	props: {
		session: Object,
		focus: Object
	},
	setup(t) {
		let n = t, r = /* @__PURE__ */ R(!1), i = /* @__PURE__ */ R(null), a = /* @__PURE__ */ R(null), o = X(() => n.session.tasks.find((e) => e.gid === n.focus?.gid)), s = /* @__PURE__ */ R("active"), c = /* @__PURE__ */ R(""), l = /* @__PURE__ */ R(""), u = /* @__PURE__ */ R(""), d = /* @__PURE__ */ R("auto"), f = /* @__PURE__ */ R(!1), p = /* @__PURE__ */ R(8), m = /* @__PURE__ */ R(0), h = /* @__PURE__ */ R(!1), g = /* @__PURE__ */ R(""), _ = /* @__PURE__ */ R(!1), v = /* @__PURE__ */ R(!1), y = /* @__PURE__ */ R("");
		Ln([() => n.focus, () => o.value?.gid], async ([e, t]) => {
			!e || !t || (s.value = "all", g.value = t, await vn(), n.focus === e && [...a.value?.querySelectorAll("[data-task]") || []].find((e) => e.dataset.task === t)?.scrollIntoView?.({ block: "nearest" }));
		}, {
			immediate: !0,
			flush: "post"
		});
		let b = X(() => i.value ? uu(n.session.tasks.find((e) => e.gid === i.value.gid)) || i.value : null), x = [
			1,
			2,
			4,
			8,
			16
		].map((e) => ({
			value: String(e),
			label: String(e)
		})), S = X(() => [
			{
				value: "0",
				label: Q("不限速")
			},
			{
				value: "1048576",
				label: "1 MB/s"
			},
			{
				value: "5242880",
				label: "5 MB/s"
			},
			{
				value: "10485760",
				label: "10 MB/s"
			}
		]), C = X(() => [
			{
				value: "auto",
				label: Q("自动（跟随加速）")
			},
			{
				value: "direct",
				label: Q("直接连接")
			},
			{
				value: "proxy",
				label: Q("当前代理"),
				disabled: !Vc(n.session.state?.proxy)
			}
		]), w = /* @__PURE__ */ Nt({}), T = /* @__PURE__ */ R("3"), E = /* @__PURE__ */ R("5"), D = /* @__PURE__ */ R("0"), O = /* @__PURE__ */ R(!1), ee = /* @__PURE__ */ R(!1), k = X(() => [
			1,
			2,
			3,
			4,
			6,
			8
		].map((e) => ({
			value: String(e),
			label: Q("{count} 个", { count: e })
		}))), A = X(() => [
			1,
			3,
			5,
			10,
			20
		].map((e) => ({
			value: String(e),
			label: Q("{count} 次", { count: e })
		}))), j = X(() => n.session.state?.download_default || Q("读取中")), M = X(() => String(n.session.state?.settings?.download?.directory || "")), te = X(() => [
			{
				value: "active",
				label: Q("待处理 {count}", { count: re.value })
			},
			{
				value: "complete",
				label: Q("已完成 {count}", { count: ie.value })
			},
			{
				value: "all",
				label: Q("全部")
			}
		]), N = X(() => n.session.tasks.reduce((e, t) => e + (Number(t.downloadSpeed) || 0), 0)), ne = X(() => n.session.tasks.filter((e) => s.value === "all" || (s.value === "complete" ? e.status === "complete" : !["complete", "removed"].includes(e.status)))), re = X(() => n.session.tasks.filter((e) => !["complete", "removed"].includes(e.status)).length), ie = X(() => n.session.tasks.filter((e) => e.status === "complete").length);
		Ln(() => n.session.state?.settings?.download, (e) => {
			e && (T.value = String(e.concurrency ?? 3), E.value = String(e.max_tries ?? 5), D.value = String(e.bytes_per_second ?? 0));
		}, {
			immediate: !0,
			deep: !0
		});
		function ae(e) {
			return Number(e.totalLength) > 0;
		}
		function oe(e) {
			return ae(e) ? Math.min(100, Math.floor(100 * Number(e.completedLength || 0) / Number(e.totalLength))) : null;
		}
		function se(e) {
			if (!ae(e) || Number(e.downloadSpeed) <= 0) return "";
			let t = (Number(e.totalLength) - Number(e.completedLength || 0)) / Number(e.downloadSpeed);
			return !Number.isFinite(t) || t <= 0 ? "" : t < 60 ? Q("约 {count} 秒", { count: Math.ceil(t) }) : Q("约 {count} 分钟", { count: Math.ceil(t / 60) });
		}
		function ce(e) {
			return e.backend !== "pinned_http" && [
				"active",
				"waiting",
				"paused"
			].includes(e.status);
		}
		function le(e) {
			let t = e.bytes_per_second;
			return t == null || S.value.some(({ value: e }) => e === String(t)) ? S.value : [...S.value, {
				value: String(t),
				label: Hc(t)
			}];
		}
		async function ue() {
			if (r.value || n.session.busy || !c.value.trim()) return;
			let e = l.value.trim(), t = {
				url: c.value.trim(),
				...e ? { filename: e } : {},
				connections: Number(p.value),
				route: d.value,
				sha256: u.value.trim(),
				...Number(m.value) > 0 ? { bytes_per_second: Number(m.value) } : {},
				...M.value ? { directory: j.value } : {}
			};
			r.value = !0, i.value = null;
			try {
				let r = uu(await n.session.run("transfer.add", t));
				if (!r) return;
				i.value = {
					...r,
					filename: r.filename || e || void 0
				}, c.value = "", l.value = "", u.value = "", await n.session.loadTasks();
			} finally {
				r.value = !1;
			}
		}
		function de(e) {
			h.value = !1;
			let t = (e.dataTransfer?.getData("text/uri-list") || e.dataTransfer?.getData("text/plain") || "").split(/\r?\n/).map((e) => e.trim()).find(Boolean);
			if (!t || !/^https?:\/\//i.test(t)) {
				n.session.error = "请拖入一个 HTTP 或 HTTPS 下载链接";
				return;
			}
			c.value = t, n.session.notice = "链接已填入，点「加入下载」";
		}
		async function fe(e, t) {
			if (e.backend !== "pinned_http" && e.status === "recoverable" && t === "resume") {
				let e = await n.session.run("transfer.recover", {});
				if (!e || e.cancelled) return;
			}
			await n.session.run("transfer.action", {
				gid: e.gid,
				action: t
			}), await n.session.loadTasks();
		}
		async function pe(e, t) {
			if (!(w[e.gid] || t === String(e.bytes_per_second))) {
				w[e.gid] = !0;
				try {
					await n.session.run("transfer.action", {
						gid: e.gid,
						action: "limit",
						bytes_per_second: Number(t)
					}, "下载限速已更新");
				} finally {
					delete w[e.gid];
				}
			}
		}
		async function me(e) {
			let t = await n.session.run("transfer.verify", { gid: e.gid });
			t && (t.verified === !1 ? n.session.error = "文件与预期校验值不一致，请核对下载来源" : n.session.notice = t.verified === !0 ? "文件校验通过" : `文件校验值：${t.sha256}`);
		}
		function he(e) {
			let t = e.path || [e.directory, e.filename].filter(Boolean).join("\\");
			if (!t) {
				n.session.error = "还没有文件路径，稍后刷新一次";
				return;
			}
			n.session.openFile(t);
		}
		function ge() {
			y.value = M.value || j.value, _.value = !0;
		}
		async function _e() {
			let e = await n.session.pickDirectory();
			e && (y.value = e);
		}
		async function ve(e) {
			if (!v.value) {
				v.value = !0;
				try {
					let t = await n.session.run("settings.update", {
						revision: n.session.state?.revision,
						settings: { download: { directory: e } }
					}, e ? "保存位置已更新" : "已恢复默认保存位置");
					t && !t.cancelled && (await n.session.refresh(), _.value = !1);
				} finally {
					v.value = !1;
				}
			}
		}
		async function ye() {
			if (!ee.value) {
				ee.value = !0;
				try {
					await n.session.run("settings.update", {
						revision: n.session.state?.revision,
						settings: { download: {
							concurrency: Number(T.value),
							max_tries: Number(E.value),
							bytes_per_second: Number(D.value)
						} }
					}, "下载设置已保存") && await n.session.refresh();
				} finally {
					ee.value = !1;
				}
			}
		}
		return (n, i) => (U(), W("section", {
			class: "download-section download-files",
			"aria-label": z(Q)("文件下载")
		}, [
			K("header", _u, [
				K("h2", null, F(z(Q)("文件下载")), 1),
				K("span", vu, F(z(Q)("链接与浏览器文件")), 1),
				K("button", {
					type: "button",
					class: "btn btn--ghost download-icon-button",
					"aria-label": z(Q)("下载设置"),
					title: z(Q)("下载设置"),
					"aria-expanded": O.value,
					onClick: i[0] ||= (e) => O.value = !O.value
				}, [q(z(Nc), { size: 16 })], 8, yu)
			]),
			O.value ? (U(), W("section", bu, [K("div", xu, [
				K("div", null, [K("span", null, F(z(Q)("同时下载")), 1), q(_l, {
					modelValue: T.value,
					"onUpdate:modelValue": i[1] ||= (e) => T.value = e,
					options: k.value,
					"aria-label": z(Q)("同时下载数量"),
					"data-download-concurrency": "",
					"menu-min-width": 110
				}, null, 8, [
					"modelValue",
					"options",
					"aria-label"
				])]),
				K("div", null, [K("span", null, F(z(Q)("失败重试")), 1), q(_l, {
					modelValue: E.value,
					"onUpdate:modelValue": i[2] ||= (e) => E.value = e,
					options: A.value,
					"aria-label": z(Q)("失败重试次数"),
					"data-download-retries": "",
					"menu-min-width": 110
				}, null, 8, [
					"modelValue",
					"options",
					"aria-label"
				])]),
				K("div", null, [K("span", null, F(z(Q)("全局限速")), 1), q(_l, {
					modelValue: D.value,
					"onUpdate:modelValue": i[3] ||= (e) => D.value = e,
					options: S.value,
					"aria-label": z(Q)("全局下载限速"),
					"data-download-limit": "",
					"menu-min-width": 120
				}, null, 8, [
					"modelValue",
					"options",
					"aria-label"
				])]),
				K("div", Su, [K("button", {
					type: "button",
					class: "btn btn--secondary",
					disabled: ee.value,
					onClick: ye
				}, F(z(Q)("保存设置")), 9, Cu)])
			])])) : Y("", !0),
			K("form", {
				class: P(["download-composer", { "is-dragging": h.value }]),
				"data-download-drop": "",
				onSubmit: Cs(ue, ["prevent"]),
				onDragover: i[15] ||= Cs(() => {}, ["prevent"]),
				onDragenter: i[16] ||= Cs((e) => h.value = !0, ["prevent"]),
				onDragleave: i[17] ||= (e) => h.value = !1,
				onDrop: Cs(de, ["prevent"])
			}, [
				K("div", wu, [
					q(z(xc), {
						size: 16,
						"aria-hidden": "true"
					}),
					B(K("input", {
						"onUpdate:modelValue": i[4] ||= (e) => c.value = e,
						name: "url",
						required: "",
						onKeydown: Ts(Cs(ue, ["prevent"]), ["enter"]),
						placeholder: z(Q)("粘贴下载链接，或拖到这里"),
						"aria-label": z(Q)("下载链接")
					}, null, 40, Tu), [[Z, c.value]]),
					K("button", {
						type: "button",
						class: "btn btn--primary download-action",
						disabled: r.value || !!t.session.busy || !c.value.trim(),
						onClick: ue
					}, [q(z(Qs), { size: 14 }), J(F(r.value ? z(Q)("正在提交…") : z(Q)("加入下载")), 1)], 8, Eu)
				]),
				K("div", Du, [K("div", Ou, [
					q(z(hc), {
						size: 13,
						"aria-hidden": "true"
					}),
					K("span", null, F(z(Q)("保存到")), 1),
					K("b", {
						"data-download-default": "",
						title: j.value
					}, F(j.value), 9, ku),
					_.value ? Y("", !0) : (U(), W("button", {
						key: 0,
						type: "button",
						class: "btn btn--ghost",
						"data-change-directory": "",
						onClick: ge
					}, F(z(Q)("更改")), 1))
				]), K("button", {
					type: "button",
					class: "btn btn--ghost",
					"aria-expanded": f.value,
					onClick: i[5] ||= (e) => f.value = !f.value
				}, [J(F(z(Q)("更多选项")), 1), (U(), G(Ur(f.value ? z(sc) : z(ac)), { size: 12 }))], 8, Au)]),
				_.value ? (U(), W("div", ju, [
					B(K("input", {
						"onUpdate:modelValue": i[6] ||= (e) => y.value = e,
						class: "nx2-input",
						"data-download-directory": "",
						"aria-label": z(Q)("下载默认保存位置"),
						placeholder: "D:\\Downloads"
					}, null, 8, Mu), [[Z, y.value]]),
					K("button", {
						type: "button",
						class: "btn btn--secondary",
						"data-browse-directory": "",
						onClick: _e
					}, F(z(Q)("浏览…")), 1),
					K("button", {
						type: "button",
						class: "btn btn--primary",
						disabled: v.value,
						onClick: i[7] ||= (e) => ve(y.value.trim())
					}, F(z(Q)("保存")), 9, Nu),
					K("button", {
						type: "button",
						class: "btn btn--ghost",
						disabled: v.value,
						onClick: i[8] ||= (e) => _.value = !1
					}, F(z(Q)("取消")), 9, Pu),
					M.value ? (U(), W("button", {
						key: 0,
						type: "button",
						class: "btn btn--ghost",
						disabled: v.value,
						onClick: i[9] ||= (e) => ve("")
					}, F(z(Q)("恢复默认")), 9, Fu)) : Y("", !0)
				])) : Y("", !0),
				f.value ? (U(), W("div", Iu, [
					K("label", null, [K("span", null, F(z(Q)("文件名")), 1), B(K("input", {
						"onUpdate:modelValue": i[10] ||= (e) => l.value = e,
						class: "nx2-input",
						onKeydown: Ts(Cs(ue, ["prevent"]), ["enter"]),
						placeholder: z(Q)("自动使用链接中的文件名")
					}, null, 40, Lu), [[Z, l.value]])]),
					K("div", null, [K("span", null, F(z(Q)("并行数量")), 1), q(_l, {
						"model-value": String(p.value),
						options: z(x),
						"aria-label": z(Q)("并行数量"),
						"data-transfer-connections": "",
						"menu-min-width": 100,
						"onUpdate:modelValue": i[11] ||= (e) => p.value = Number(e)
					}, null, 8, [
						"model-value",
						"options",
						"aria-label"
					])]),
					K("div", null, [K("span", null, F(z(Q)("本次限速")), 1), q(_l, {
						"model-value": String(m.value),
						options: S.value,
						"aria-label": z(Q)("下载限速"),
						"data-transfer-speed": "",
						"menu-min-width": 120,
						"onUpdate:modelValue": i[12] ||= (e) => m.value = Number(e)
					}, null, 8, [
						"model-value",
						"options",
						"aria-label"
					])]),
					K("label", null, [K("span", null, F(z(Q)("SHA-256（可选）")), 1), B(K("input", {
						"onUpdate:modelValue": i[13] ||= (e) => u.value = e,
						class: "nx2-input",
						onKeydown: Ts(Cs(ue, ["prevent"]), ["enter"]),
						placeholder: z(Q)("下载完成后自动校验")
					}, null, 40, Ru), [[Z, u.value]])]),
					K("div", null, [K("span", null, F(z(Q)("线路")), 1), q(_l, {
						modelValue: d.value,
						"onUpdate:modelValue": i[14] ||= (e) => d.value = e,
						options: C.value,
						"aria-label": z(Q)("下载线路"),
						"data-transfer-route": "",
						"menu-min-width": 180
					}, null, 8, [
						"modelValue",
						"options",
						"aria-label"
					])])
				])) : Y("", !0)
			], 34),
			K("div", zu, [q(hu, {
				modelValue: s.value,
				"onUpdate:modelValue": i[18] ||= (e) => s.value = e,
				options: te.value,
				label: z(Q)("筛选文件下载")
			}, null, 8, [
				"modelValue",
				"options",
				"label"
			]), K("span", Bu, [
				q(z(Qs), {
					size: 13,
					"aria-hidden": "true"
				}),
				J(F(z(Hc)(N.value)), 1),
				K("span", null, F(z(Q)("总速度")), 1)
			])]),
			b.value ? (U(), G(lu, {
				key: b.value.gid,
				task: b.value
			}, null, 8, ["task"])) : Y("", !0),
			K("div", {
				ref_key: "taskList",
				ref: a,
				class: "download-list"
			}, [(U(!0), W(H, null, V(ne.value, (n) => (U(), W("article", {
				key: n.gid,
				class: P(["download-row", { "download-row--focused": o.value?.gid === n.gid }]),
				"data-task": n.gid,
				"data-stage": n.status,
				title: n.status === "complete" ? z(Q)("双击打开文件") : "",
				onDblclick: (e) => n.status === "complete" && he(n)
			}, [
				K("span", Hu, [q(z(mc), {
					size: 19,
					"stroke-width": 1.65,
					"aria-hidden": "true"
				})]),
				K("div", Uu, [
					K("div", Wu, [K("strong", { title: n.filename }, F(n.filename || z(Q)("未命名下载")), 9, Gu), n.source === "browser" ? (U(), W("span", Ku, F(z(Q)("浏览器")), 1)) : Y("", !0)]),
					K("div", qu, [
						K("span", { class: P(["download-state", { "is-error": n.status === "error" }]) }, [n.status === "complete" ? (U(), G(z(ic), {
							key: 0,
							size: 12,
							"aria-hidden": "true"
						})) : n.status === "paused" ? (U(), G(z(Tc), {
							key: 1,
							size: 12,
							"aria-hidden": "true"
						})) : n.status === "active" ? (U(), G(z(Sc), {
							key: 2,
							size: 12,
							class: "download-spin",
							"aria-hidden": "true"
						})) : Y("", !0), J(F(z(Q)(z(Uc)(n.status))), 1)], 2),
						K("span", null, [J(F(z(e)(n.completedLength)), 1), ae(n) ? (U(), W(H, { key: 0 }, [J(" / " + F(z(e)(n.totalLength)), 1)], 64)) : ["complete", "removed"].includes(n.status) ? Y("", !0) : (U(), W(H, { key: 1 }, [J(" · " + F(z(Q)("总量未知")), 1)], 64))]),
						n.status === "active" && Number(n.downloadSpeed) > 0 ? (U(), W("span", Ju, [J(F(z(Hc)(n.downloadSpeed)), 1), se(n) ? (U(), W(H, { key: 0 }, [J(" · " + F(se(n)), 1)], 64)) : Y("", !0)])) : n.status === "active" && !Number(n.completedLength) ? (U(), W("span", Yu, F(z(Q)("尚未收到数据")), 1)) : Y("", !0)
					]),
					![
						"complete",
						"removed",
						"error"
					].includes(n.status) && (ae(n) || n.status === "active") ? (U(), W("div", Xu, [K("progress", {
						class: "download-progress",
						value: ae(n) ? Math.min(Number(n.completedLength || 0), Number(n.totalLength)) : void 0,
						max: ae(n) ? Number(n.totalLength) : 1,
						"aria-label": n.filename || z(Q)("文件下载")
					}, null, 8, Zu), oe(n) === null ? Y("", !0) : (U(), W("span", Qu, F(oe(n)) + "%", 1))])) : Y("", !0),
					n.status === "error" ? (U(), W("p", $u, F(n.errorText || z(Q)("下载失败，请检查链接或稍后重试")), 1)) : Y("", !0),
					n.status === "complete" ? (U(), W("p", {
						key: 2,
						class: "download-row__path",
						title: n.directory
					}, F(n.directory || j.value), 9, ed)) : Y("", !0)
				]),
				K("div", td, [
					n.status === "active" || n.status === "waiting" ? (U(), W("button", {
						key: 0,
						class: "btn btn--secondary download-icon-button",
						"aria-label": z(Q)("暂停下载"),
						title: z(Q)("暂停下载"),
						"data-task-action": "pause",
						disabled: !!t.session.busy,
						onClick: (e) => fe(n, "pause")
					}, [q(z(Tc), { size: 15 })], 8, nd)) : ["paused", "recoverable"].includes(n.status) ? (U(), W("button", {
						key: 1,
						class: "btn btn--secondary download-icon-button",
						"aria-label": z(Q)("继续下载"),
						title: z(Q)("继续下载"),
						"data-task-action": "resume",
						disabled: !!t.session.busy,
						onClick: (e) => fe(n, "resume")
					}, [q(z(Ec), { size: 15 })], 8, rd)) : Y("", !0),
					n.status === "error" && n.canRetry === !0 ? (U(), W("button", {
						key: 2,
						type: "button",
						class: "btn btn--secondary download-action",
						"data-task-action": "retry",
						disabled: !!t.session.busy,
						onClick: (e) => fe(n, "retry")
					}, [q(z(Ec), { size: 14 }), J(F(z(Q)("重试")), 1)], 8, id)) : Y("", !0),
					n.status === "complete" ? (U(), W("button", {
						key: 3,
						class: "btn btn--secondary download-action",
						"data-task-open": "",
						onClick: (e) => he(n)
					}, [q(z(hc), { size: 14 }), J(F(z(Q)("打开")), 1)], 8, ad)) : Y("", !0),
					[
						"active",
						"waiting",
						"paused",
						"recoverable"
					].includes(n.status) ? (U(), W("button", {
						key: 4,
						class: "btn btn--ghost download-icon-button",
						"aria-label": z(Q)("取消下载"),
						title: z(Q)("取消下载"),
						disabled: !!t.session.busy,
						"data-task-action": "cancel",
						onClick: (e) => fe(n, "cancel")
					}, [q(z(Rc), { size: 15 })], 8, od)) : Y("", !0),
					K("button", {
						class: "btn btn--ghost download-icon-button",
						"data-task-toggle": "",
						"aria-label": g.value === n.gid ? z(Q)("收起下载详情") : z(Q)("展开下载详情"),
						title: z(Q)("下载详情"),
						"aria-expanded": g.value === n.gid,
						onClick: (e) => g.value = g.value === n.gid ? "" : n.gid
					}, [(U(), G(Ur(g.value === n.gid ? z(sc) : z(ac)), { size: 14 }))], 8, sd)
				]),
				g.value === n.gid ? (U(), W("div", cd, [K("div", ld, [K("span", null, F(z(Q)("保存到")), 1), K("b", null, F(n.directory || j.value), 1)]), ce(n) || n.status === "complete" ? (U(), W("div", ud, [
					ce(n) ? (U(), W("span", dd, F(z(Q)("单任务限速")), 1)) : Y("", !0),
					ce(n) ? (U(), G(_l, {
						key: 1,
						"model-value": n.bytes_per_second == null ? "" : String(n.bytes_per_second),
						placeholder: z(Q)("未读取"),
						options: le(n),
						disabled: !!t.session.busy || !!w[n.gid],
						"aria-label": z(Q)("下载速度限制"),
						"data-transfer-task-limit": "",
						"menu-min-width": 120,
						"onUpdate:modelValue": (e) => pe(n, e)
					}, null, 8, [
						"model-value",
						"placeholder",
						"options",
						"disabled",
						"aria-label",
						"onUpdate:modelValue"
					])) : Y("", !0),
					ce(n) && n.status === "waiting" ? (U(), W("button", {
						key: 2,
						class: "btn btn--ghost",
						disabled: !!t.session.busy,
						onClick: (e) => fe(n, "first")
					}, [q(z(rc), { size: 13 }), J(F(z(Q)("优先下载")), 1)], 8, fd)) : Y("", !0),
					n.status === "complete" ? (U(), W("button", {
						key: 3,
						class: "btn btn--ghost",
						onClick: (e) => me(n)
					}, [q(z(Pc), { size: 13 }), J(F(z(Q)("校验文件")), 1)], 8, pd)) : Y("", !0)
				])) : Y("", !0)])) : Y("", !0)
			], 42, Vu))), 128)), ne.value.length ? Y("", !0) : (U(), W("div", md, [q(z(lc), {
				size: 24,
				"stroke-width": 1.3,
				"aria-hidden": "true"
			}), K("div", null, [K("strong", null, F(s.value === "complete" ? z(Q)("还没有完成的文件") : s.value === "all" ? z(Q)("还没有下载记录") : z(Q)("当前没有进行中的文件")), 1), K("p", null, F(s.value === "complete" ? z(Q)("完成的文件会保留在这里。") : z(Q)("粘贴链接，或从浏览器开始下载。")), 1)])]))], 512)
		], 8, gu));
	}
}, gd = { class: "nx2-page" }, _d = { class: "nx2-group" }, vd = {
	key: 0,
	class: "nx2-rows"
}, yd = { class: "nx2-row-label" }, bd = { class: "nx2-mono" }, xd = { class: "nx2-row-hint" }, Sd = ["title"], Cd = {
	key: 1,
	class: "nx2-empty-line"
}, wd = { class: "nx2-group" }, Td = { class: "nx2-group-head" }, Ed = { class: "nx2-row-hint" }, Dd = ["disabled"], Od = {
	key: 0,
	class: "nx2-table"
}, kd = { class: "nx2-mono" }, Ad = { class: "nx2-mono nx2-dim" }, jd = {
	key: 1,
	class: "nx2-empty-line"
}, Md = {
	key: 2,
	class: "nx2-note nx2-bad",
	role: "alert"
}, Nd = { class: "nx2-group" }, Pd = { class: "nx2-rows" }, Fd = { class: "nx2-row nx2-row--action" }, Id = {
	__name: "InterconnectView",
	props: { session: Object },
	setup(e) {
		let t = e, n = /* @__PURE__ */ R([]), r = /* @__PURE__ */ R(!1), i = /* @__PURE__ */ R(""), a = X(() => t.session.interfaces || []), o = X(() => a.value.flatMap((e) => (e.ipv4 || []).map((t) => ({
			name: e.name,
			ip: t,
			gateway: (e.gateway || [])[0] || "",
			dns: (e.dns || []).join("、")
		})))), s = X(() => n.value.filter((e) => String(e.state || "").toLowerCase() === "reachable").length);
		async function c() {
			r.value = !0, i.value = "";
			try {
				let e = await t.session.read("lan");
				e && (n.value = e.devices || []);
			} finally {
				r.value = !1;
			}
		}
		function l() {
			window.dispatchEvent(new CustomEvent("sunday:open-app-page", { detail: { view: "account" } }));
		}
		return Mr(c), (e, t) => (U(), W("div", gd, [
			K("section", _d, [t[0] ||= K("header", { class: "nx2-group-head" }, [K("h2", null, "本机"), K("span", { class: "nx2-row-hint" }, "这台电脑在局域网里的身份")], -1), o.value.length ? (U(), W("div", vd, [(U(!0), W(H, null, V(o.value, (e) => (U(), W("div", {
				key: e.name + e.ip,
				class: "nx2-row nx2-row--cols"
			}, [
				K("span", yd, F(e.name), 1),
				K("b", bd, F(e.ip), 1),
				K("span", xd, "网关 " + F(e.gateway || "—"), 1),
				K("span", {
					class: "nx2-row-hint nx2-ellipsis",
					title: e.dns
				}, "DNS " + F(e.dns || "—"), 9, Sd)
			]))), 128))])) : (U(), W("p", Cd, "还没有读到本机地址，稍后刷新一次。"))]),
			K("section", wd, [
				K("header", Td, [
					t[1] ||= K("h2", null, "局域网设备", -1),
					K("span", Ed, F(n.value.length) + " 台，其中 " + F(s.value) + " 台可达", 1),
					K("button", {
						class: "nx2-icon",
						"aria-label": "刷新局域网设备",
						disabled: r.value,
						onClick: c
					}, [q(z(kc), { size: 14 })], 8, Dd)
				]),
				n.value.length ? (U(), W("table", Od, [t[2] ||= K("thead", null, [K("tr", null, [
					K("th", null, "地址"),
					K("th", null, "物理地址"),
					K("th", null, "状态")
				])], -1), K("tbody", null, [(U(!0), W(H, null, V(n.value, (e) => (U(), W("tr", { key: e.IPAddress }, [
					K("td", kd, F(e.IPAddress), 1),
					K("td", Ad, F(e.LinkLayerAddress || "—"), 1),
					K("td", null, F(e.state === "Reachable" ? "可达" : e.state === "Stale" ? "过期缓存" : e.state || "未知"), 1)
				]))), 128))])])) : (U(), W("p", jd, "邻居缓存里还没有设备。")),
				t[3] ||= K("p", { class: "nx2-note" }, "来自系统邻居缓存，只能说明近期通信过，不代表现在都在线。", -1),
				i.value ? (U(), W("p", Md, F(i.value), 1)) : Y("", !0)
			]),
			K("section", Nd, [t[6] ||= K("header", { class: "nx2-group-head" }, [K("h2", null, "我的设备")], -1), K("div", Pd, [K("div", Fd, [t[5] ||= K("span", { class: "nx2-row-value" }, "配对、发文件、远程操作都在「设备连接」里完成，这里不重复一套。", -1), K("button", {
				class: "btn en-action btn--secondary",
				"data-open-device-page": "",
				onClick: l
			}, [t[4] ||= J("打开设备连接", -1), q(z(nc), { size: 13 })])])])]),
			t[7] ||= K("section", { class: "nx2-group" }, [K("header", { class: "nx2-group-head" }, [K("h2", null, "私人网络（虚拟局域网）"), K("span", { class: "nx2-tag" }, "尚未提供")]), K("p", { class: "nx2-note" }, " 让异地设备像在同一局域网里互访（共享文件夹、NAS、局域网应用）属于可选增强， 需要先评估内核许可与资源占用。当前版本没有实现，界面也不会假装已开启。 ")], -1)
		]));
	}
}, Ld = { class: "nx2-page" }, Rd = {
	class: "nx2-check",
	"data-network-check-block": ""
}, zd = ["disabled"], Bd = {
	key: 0,
	class: "nx2-group",
	"data-network-result": ""
}, Vd = { class: "nx2-note" }, Hd = ["aria-expanded"], Ud = {
	key: 0,
	class: "nx2-rows"
}, Wd = { class: "nx2-row-label" }, Gd = ["title"], Kd = { class: "nx2-note" }, qd = { class: "nx2-group" }, Jd = ["disabled"], Yd = { class: "nx2-radio-row" }, Xd = {
	key: 0,
	class: "nx2-site-result",
	"data-site-result": ""
}, Zd = { class: "nx2-mono" }, Qd = { class: "nx2-row-hint" }, $d = { class: "nx2-note" }, ef = ["aria-expanded"], tf = {
	key: 0,
	class: "nx2-rows",
	"data-check-evidence": ""
}, nf = { class: "nx2-row-label" }, rf = { class: "nx2-row-hint" }, af = ["title"], of = {
	key: 1,
	class: "nx2-empty-line"
}, sf = {
	key: 1,
	class: "nx2-group"
}, cf = { class: "nx2-group-head" }, lf = { class: "nx2-row-hint" }, uf = { class: "nx2-rows" }, df = ["onClick"], ff = { class: "nx2-row-value" }, pf = { class: "nx2-row-hint" }, mf = {
	__name: "DiagnoseView",
	props: {
		session: Object,
		report: Object
	},
	setup(e) {
		let t = e, n = /* @__PURE__ */ R("github.com"), r = /* @__PURE__ */ R(null), i = /* @__PURE__ */ R("basic"), a = /* @__PURE__ */ R(!0), o = /* @__PURE__ */ R(!1);
		Ln(() => t.report, (e) => {
			e && (e.kind === "network" ? s.value = e : (r.value = e, n.value = e.target || n.value, o.value = !1));
		}, { immediate: !0 });
		let s = /* @__PURE__ */ R([...t.session.state?.reports || []].reverse().find((e) => e.kind === "network") || null), c = X(() => t.session.busy === "diagnose");
		async function l() {
			let e = await t.session.run("diagnose", { kind: "network" }, "");
			e?.report && (s.value = e.report, a.value = !0);
		}
		let u = X(() => {
			let e = t.session.state?.reports || [], n = r.value || [...e].reverse().find((e) => e.kind !== "network") || null;
			return n && n.kind !== "network" ? n : null;
		});
		async function d() {
			let e = await t.session.diagnose(n.value, i.value);
			e?.report && (r.value = e.report, o.value = !1);
		}
		function f(e) {
			if (e.kind === "network") {
				s.value = e, a.value = !0;
				return;
			}
			r.value = e, o.value = !1;
		}
		function p(e) {
			return {
				本机网络: "本机网络",
				网关: "网关与局域网",
				DNS: "域名解析",
				外网连接: "外网连接",
				代理: "代理设置"
			}[e] || e;
		}
		function m(e) {
			return {
				DNS: "域名解析",
				TCP: "建立连接",
				"TLS / HTTP": "安全连接与响应",
				Ping: "响应延迟",
				Traceroute: "访问路径",
				ICMP: "网络响应"
			}[e] || e;
		}
		let h = X(() => [...t.session.state?.reports || []].reverse().slice(0, 8));
		return (t, r) => (U(), W("div", Ld, [
			K("section", Rd, [K("div", null, [K("h2", null, [q(z(Zs), {
				size: 16,
				"stroke-width": 1.9
			}), r[6] ||= J("检查这台电脑的网络", -1)]), r[7] ||= K("p", { class: "nx2-note" }, "本机、网关、域名解析、外网、代理五层一次看完，不用先想一个网址。", -1)]), K("button", {
				class: "btn en-action btn--primary en-action--large",
				"data-network-check": "",
				disabled: c.value,
				onClick: l
			}, [q(z(Zs), { size: 15 }), J(F(c.value ? "检查中…" : "检查网络"), 1)], 8, zd)]),
			s.value ? (U(), W("section", Bd, [
				K("p", { class: P(["nx2-verdict", { "nx2-bad": s.value.failures > 0 }]) }, F(s.value.conclusion?.text || "检查完成"), 3),
				K("p", Vd, F(s.value.conclusion?.suggestion), 1),
				K("button", {
					class: "nx2-link",
					"aria-expanded": a.value,
					"data-network-evidence-toggle": "",
					onClick: r[0] ||= (e) => a.value = !a.value
				}, [J(F(a.value ? "收起检查详情" : "查看检查详情"), 1), q(z(oc), {
					size: 12,
					class: P({ "is-open": a.value })
				}, null, 8, ["class"])], 8, Hd),
				a.value ? (U(), W("div", Ud, [(U(!0), W(H, null, V(s.value.checks || [], (e, t) => (U(), W("div", {
					key: t,
					class: "nx2-row nx2-row--cols"
				}, [
					K("span", Wd, F(p(e.stage)), 1),
					K("span", { class: P(["nx2-tag", e.ok ? "is-ok" : "is-bad"]) }, [(U(), G(Ur(e.ok ? z(ic) : z(Rc)), { size: 11 })), J(F(e.ok ? "通过" : "未通过"), 1)], 2),
					K("span", {
						class: "nx2-row-hint nx2-ellipsis",
						title: e.evidence
					}, F(e.evidence), 9, Gd)
				]))), 128))])) : Y("", !0),
				K("p", Kd, "检查时间 " + F(z(Wc)(s.value.time)) + " · 只报告测量结果，没有改动任何系统设置。", 1)
			])) : Y("", !0),
			K("section", qd, [
				r[11] ||= K("header", { class: "nx2-group-head" }, [K("h2", null, "检查某个网站")], -1),
				K("form", {
					class: "nx2-composer nx2-composer--inline",
					"data-diagnose-form": "",
					onSubmit: Cs(d, ["prevent"])
				}, [B(K("input", {
					"onUpdate:modelValue": r[1] ||= (e) => n.value = e,
					name: "target",
					class: "nx2-input nx2-input--lg",
					placeholder: "例如 github.com",
					required: "",
					"aria-label": "检测网站"
				}, null, 512), [[Z, n.value]]), K("button", {
					class: "btn en-action btn--secondary",
					disabled: !!e.session.busy
				}, [q(z(Mc), { size: 13 }), J(F(e.session.busy === "diagnose" ? "检查中…" : "开始检测"), 1)], 8, Jd)], 32),
				K("div", Yd, [
					K("label", null, [B(K("input", {
						"onUpdate:modelValue": r[2] ||= (e) => i.value = e,
						type: "radio",
						value: "basic"
					}, null, 512), [[ps, i.value]]), r[8] ||= J("快速检查", -1)]),
					K("label", null, [B(K("input", {
						"onUpdate:modelValue": r[3] ||= (e) => i.value = e,
						type: "radio",
						value: "ping"
					}, null, 512), [[ps, i.value]]), r[9] ||= J("加测延迟", -1)]),
					K("label", null, [B(K("input", {
						"onUpdate:modelValue": r[4] ||= (e) => i.value = e,
						type: "radio",
						value: "traceroute"
					}, null, 512), [[ps, i.value]]), r[10] ||= J("查看访问路径", -1)])
				]),
				u.value ? (U(), W("div", Xd, [
					K("p", { class: P(["nx2-verdict", { "nx2-bad": u.value.failures > 0 }]) }, [K("b", Zd, F(u.value.target), 1), K("span", Qd, F(u.value.failures > 0 ? "有未通过的检查" : "检查通过"), 1)], 2),
					K("p", $d, [J(F(u.value.conclusion?.text), 1), u.value.conclusion?.suggestion ? (U(), W(H, { key: 0 }, [J(" · " + F(u.value.conclusion.suggestion), 1)], 64)) : Y("", !0)]),
					K("button", {
						class: "nx2-link",
						"aria-expanded": o.value,
						"data-site-evidence-toggle": "",
						onClick: r[5] ||= (e) => o.value = !o.value
					}, [J(F(o.value ? "收起" : "查看检查详情"), 1), q(z(oc), {
						size: 12,
						class: P({ "is-open": o.value })
					}, null, 8, ["class"])], 8, ef),
					o.value ? (U(), W("div", tf, [(U(!0), W(H, null, V(u.value.checks || [], (e, t) => (U(), W("div", {
						key: t,
						class: "nx2-row nx2-row--cols"
					}, [
						K("span", nf, F(m(e.stage)), 1),
						K("span", { class: P(["nx2-tag", e.ok ? "is-ok" : "is-bad"]) }, [(U(), G(Ur(e.ok ? z(ic) : z(Rc)), { size: 11 })), J(F(e.ok ? "通过" : "未通过"), 1)], 2),
						K("span", rf, F(e.ms == null ? "" : `${e.ms} ms`), 1),
						K("span", {
							class: "nx2-row-hint nx2-ellipsis",
							title: e.evidence
						}, F(e.evidence || e.address || e.addresses?.join("、") || (e.status ? `响应 ${e.status}` : "")), 9, af)
					]))), 128))])) : Y("", !0)
				])) : (U(), W("p", of, "还没有检查过网站。输入域名后点「开始检测」。"))
			]),
			h.value.length ? (U(), W("section", sf, [K("header", cf, [r[12] ||= K("h2", null, "最近检查", -1), K("span", lf, F(h.value.length) + " 条", 1)]), K("div", uf, [(U(!0), W(H, null, V(h.value, (e) => (U(), W("button", {
				key: e.id,
				class: "nx2-row nx2-row--button",
				onClick: (t) => f(e)
			}, [
				K("span", ff, F(e.kind === "network" ? "整机网络" : e.target), 1),
				K("span", { class: P(["nx2-tag", e.failures > 0 ? "is-bad" : "is-ok"]) }, F(e.failures > 0 ? "有未通过项" : "通过"), 3),
				K("span", pf, F(z(Wc)(e.time)), 1),
				q(z(oc), { size: 13 })
			], 8, df))), 128))])])) : Y("", !0)
		]));
	}
}, hf = {
	class: "nx-panel nx-speed",
	"data-network-chart": ""
}, gf = { class: "nx-panel-heading" }, _f = { class: "nx-speed-values" }, vf = { class: "nx-plot" }, yf = {
	key: 0,
	viewBox: "0 0 640 164",
	preserveAspectRatio: "none",
	role: "img",
	"aria-label": "实时下载和上传速度趋势"
}, bf = ["d"], xf = ["d"], Sf = ["d"], Cf = ["d"], wf = {
	key: 1,
	class: "nx-chart-wait"
}, Tf = { class: "nx-chart-axis" }, Ef = { key: 0 }, Df = {
	__name: "SpeedChart",
	props: {
		history: {
			type: Array,
			default: () => []
		},
		traffic: {
			type: Object,
			default: null
		},
		compact: Boolean
	},
	setup(t) {
		let n = t, r = `nx-speed-${_r().replace(/:/g, "")}`, i = X(() => Math.max(1024, ...n.history.flatMap((e) => [Number(e.download || 0), Number(e.upload || 0)])));
		function a(e) {
			let t = n.history;
			return t.length < 2 ? "" : t.map((n, r) => `${r ? "L" : "M"}${(r / (t.length - 1) * 640).toFixed(2)},${(154 - Number(n[e] || 0) / i.value * 138).toFixed(2)}`).join(" ");
		}
		let o = X(() => a("download")), s = X(() => a("upload")), c = X(() => o.value ? `${o.value} L640,164 L0,164 Z` : "");
		return (n, a) => (U(), W("section", hf, [
			K("div", gf, [K("h2", null, [q(z(Zs), { size: 17 }), a[0] ||= J("实时网速", -1)]), a[1] ||= K("span", { class: "nx-subtle" }, "系统接口", -1)]),
			K("div", _f, [K("span", null, [
				q(z($s), { size: 17 }),
				K("strong", null, F(z(Hc)(t.traffic?.download)), 1),
				a[2] ||= K("small", null, "下载", -1)
			]), K("span", null, [
				q(z(rc), { size: 17 }),
				K("strong", null, F(z(Hc)(t.traffic?.upload)), 1),
				a[3] ||= K("small", null, "上传", -1)
			])]),
			K("div", vf, [t.history.length > 1 ? (U(), W("svg", yf, [
				K("defs", null, [K("linearGradient", {
					id: r,
					x1: "0",
					x2: "0",
					y1: "0",
					y2: "1"
				}, [...a[4] ||= [K("stop", {
					offset: "0%",
					"stop-color": "currentColor",
					"stop-opacity": ".18"
				}, null, -1), K("stop", {
					offset: "100%",
					"stop-color": "currentColor",
					"stop-opacity": "0"
				}, null, -1)]])]),
				(U(), W(H, null, V([
					26,
					72,
					118,
					163
				], (e) => K("path", {
					key: e,
					d: `M0,${e}H640`,
					class: "nx-chart-grid"
				}, null, 8, bf)), 64)),
				K("path", {
					d: c.value,
					style: ce({ fill: `url(#${r})` }),
					class: "nx-chart-area"
				}, null, 12, xf),
				K("path", {
					d: s.value,
					class: "nx-chart-upload"
				}, null, 8, Sf),
				K("path", {
					d: o.value,
					class: "nx-chart-download"
				}, null, 8, Cf)
			])) : (U(), W("div", wf, [
				q(z(Zs), { size: 22 }),
				a[5] ||= K("span", null, "正在收集网速变化", -1),
				a[6] ||= K("small", null, "新的采样会自动显示在这里", -1)
			]))]),
			K("div", Tf, [
				K("span", null, F(t.history.length > 1 ? "较早" : "等待采样"), 1),
				t.history.length > 1 ? (U(), W("span", Ef, "最高 " + F(z(e)(i.value)) + "/s", 1)) : Y("", !0),
				a[7] ||= K("span", null, "现在", -1)
			])
		]));
	}
}, Of = {
	class: "nx2-page",
	"data-easynet-section": "acceleration"
}, kf = {
	class: "nx2-station nx-accel-control",
	"data-acceleration-station": ""
}, Af = { class: "nx2-station-top" }, jf = { class: "nx2-station-title" }, Mf = { class: "nx2-row-hint" }, Nf = {
	class: "en-path",
	"aria-label": "加速线路"
}, Pf = { class: "nx2-group" }, Ff = { class: "nx2-row nx2-row--cols" }, If = { class: "nx2-row-value" }, Lf = { class: "nx2-station" }, Rf = { class: "nx2-station-top" }, zf = ["disabled"], Bf = { class: "nx2-station-state" }, Vf = { class: "nx2-group" }, Hf = { class: "nx2-group-head" }, Uf = {
	key: 0,
	class: "nx2-rows"
}, Wf = { class: "nx2-row-value" }, Gf = { class: "nx2-row-hint" }, Kf = {
	key: 1,
	class: "nx2-empty-line"
}, qf = {
	__name: "DashboardView",
	props: { session: Object },
	emits: ["navigate", "diagnostic"],
	setup(e, { emit: t }) {
		let n = e, r = t, i = X(() => !!n.session.accelerated), a = X(() => n.session.systemAccelerated && n.session.ownedProxy?.request?.server === n.session.systemProxy?.server), o = X(() => i.value && n.session.systemProxyReady && (a.value || !n.session.systemProxy?.enabled && !n.session.ownedProxy)), s = X(() => !n.session.connectionError && Vc(n.session.state?.proxy)), c = X(() => ({
			accelerator: "本机加速",
			proxy: "订阅代理",
			system: "系统代理",
			general: "通用代理",
			direct: "直接连接"
		})[n.session.state?.routes?.automatic] || "由系统选择"), l = X(() => {
			let e = n.session.state?.routes?.distribution?.kind;
			return e === "accelerator" ? "本机加速" : e === "proxy" ? "订阅代理" : {
				direct: "直接连接",
				system: "系统代理",
				general: "通用代理"
			}[e] || "按通用设置自动选择";
		}), u = X(() => [...n.session.state?.events || []].reverse().slice(0, 4));
		async function d() {
			await n.session.toggleAcceleration();
		}
		return (t, n) => (U(), W("div", Of, [
			K("section", kf, [K("div", Af, [
				K("span", { class: P(["nx2-station-icon", { "is-on": i.value }]) }, [q(z(Oc), {
					size: 18,
					"stroke-width": 1.8
				})], 2),
				K("span", jf, [n[3] ||= J("应用内加速", -1), K("small", Mf, F(i.value ? "已开启" : "未开启"), 1)]),
				q(Sl, {
					"data-acceleration": "",
					label: "本机加速",
					"model-value": i.value,
					disabled: !!e.session.busy || e.session.systemAccelerated,
					"onUpdate:modelValue": d
				}, null, 8, ["model-value", "disabled"])
			]), n[4] ||= K("p", { class: "nx2-station-state" }, "自动下载和支持的资源会优先使用本机加速。指定直连或代理的任务保持原选择。", -1)]),
			K("section", Nf, [
				K("div", null, [n[5] ||= K("span", null, "自动下载", -1), K("strong", null, F(c.value), 1)]),
				K("div", null, [n[6] ||= K("span", null, "加速连接失败时", -1), K("strong", null, F(i.value && s.value ? "代理已就绪，按任务回退" : "订阅代理未作为备用"), 1)]),
				K("button", {
					class: "en-link",
					onClick: n[0] ||= (e) => r("navigate", "proxy")
				}, [n[7] ||= J("管理代理", -1), q(z(oc), { size: 15 })])
			]),
			K("section", Pf, [n[10] ||= K("header", { class: "nx2-group-head" }, [K("h2", null, "资源下载")], -1), K("div", Ff, [
				n[8] ||= K("span", { class: "nx2-row-label" }, "语音包与更新", -1),
				K("span", If, F(l.value), 1),
				n[9] ||= K("span", { class: "nx2-row-hint" }, "通用设置中的代理和例外优先。自动线路不可用时可回退直连。", -1)
			])]),
			K("section", Lf, [K("div", Rf, [n[11] ||= K("span", { class: "nx2-station-title" }, "Windows 系统代理", -1), K("button", {
				class: "btn en-action btn--secondary",
				"data-system-scope": "",
				disabled: !!e.session.busy || !o.value,
				onClick: n[1] ||= (t) => e.session.toggleSystemAcceleration()
			}, F(a.value ? "恢复原设置" : "用于 Windows"), 9, zf)]), K("p", Bf, F(e.session.systemProxyReady ? a.value ? "系统正在使用加速。请先恢复原设置，再关闭应用内加速。" : e.session.systemProxy?.enabled ? "保留现有系统代理。" : e.session.ownedProxy ? "系统设置已变化，请在 Windows 中检查代理。" : i.value ? "点击后，遵循系统代理的其他应用也会使用本机端口。" : "请先开启应用内加速。" : "无法读取系统设置"), 1)]),
			q(Df, {
				history: e.session.state?.history || [],
				traffic: e.session.state?.traffic
			}, null, 8, ["history", "traffic"]),
			K("section", Vf, [K("header", Hf, [n[13] ||= K("h2", null, "最近活动", -1), K("button", {
				class: "nx2-link",
				onClick: n[2] ||= (e) => r("navigate", "advanced")
			}, [n[12] ||= J("查看记录", -1), q(z(oc), { size: 12 })])]), u.value.length ? (U(), W("div", Uf, [(U(!0), W(H, null, V(u.value, (e, t) => (U(), W("div", {
				key: t,
				class: "nx2-row"
			}, [K("span", Wf, F(e.message), 1), K("span", Gf, F(z(Wc)(e.time)), 1)]))), 128))])) : (U(), W("p", Kf, "还没有事件。"))])
		]));
	}
}, Jf = { class: "nx2-group nx-nodes" }, Yf = { class: "nx2-group-head" }, Xf = { class: "nx2-row-hint" }, Zf = ["disabled"], Qf = {
	key: 0,
	class: "nx-filter-tabs",
	role: "group",
	"aria-label": "线路分组"
}, $f = ["aria-pressed", "onClick"], ep = { class: "nx2-rows" }, tp = [
	"data-node",
	"aria-pressed",
	"disabled",
	"onClick"
], np = { class: "nx2-node-check" }, rp = { class: "nx2-node-name" }, ip = {
	key: 0,
	class: "nx2-row-hint nx2-ellipsis"
}, ap = { class: "nx2-node-meter" }, op = { class: "nx2-node-ms" }, sp = [
	"disabled",
	"aria-label",
	"onClick"
], cp = {
	key: 0,
	class: "nx2-empty-line",
	role: "status"
}, lp = {
	__name: "NodePicker",
	props: {
		session: Object,
		compact: Boolean
	},
	emits: ["import"],
	setup(e) {
		let t = e, n = /* @__PURE__ */ R(""), r = /* @__PURE__ */ R(""), i = /* @__PURE__ */ R({}), a = X(() => {
			let e = Object.entries(t.session.proxy?.proxies || {}).filter(([, e]) => Array.isArray(e.all) && e.type === "Selector"), n = t.session.proxy?.mode === "global";
			return e.sort(([e], [t]) => Number(t === "GLOBAL") * (n ? 1 : -1) - Number(e === "GLOBAL") * (n ? 1 : -1));
		});
		Ln(a, (e) => {
			e.some(([e]) => e === n.value) || (n.value = e[0]?.[0] || "");
		}, { immediate: !0 });
		let o = X(() => a.value.find(([e]) => e === n.value)?.[1]);
		Ln(n, () => {
			r.value = "";
		});
		let s = X(() => (o.value?.all || []).filter((e) => e.toLowerCase().includes(r.value.toLowerCase())));
		function c(e, n = 0) {
			let r = t.session.proxy?.proxies?.[e];
			if (!r) return 0;
			let i = Number(r.history?.at(-1)?.delay);
			if (i > 0) return i;
			let a = r.now;
			return n >= 4 || !a || a === e ? 0 : c(a, n + 1);
		}
		function l(e) {
			let t = i.value[e] ?? c(e);
			return Number(t) > 0 ? Number(t) : 0;
		}
		function u(e) {
			let t = l(e);
			return t > 0 ? `${t} ms` : "未测速";
		}
		function d(e) {
			let n = t.session.proxy?.proxies?.[e];
			if (!n || !Array.isArray(n.all)) return "";
			let r = n.now;
			return r && r !== e ? r : "";
		}
		function f(e) {
			let t = l(e);
			return t ? Math.max(8, Math.round(100 - Math.min(100, t / 3))) : 8;
		}
		function p(e) {
			let t = l(e);
			return t ? t <= 90 ? "is-fast" : t <= 200 ? "is-mid" : "is-slow" : "is-unknown";
		}
		async function m(e) {
			let n = await t.session.run("proxy.delay", { name: e });
			n?.delay != null && (i.value[e] = n.delay);
		}
		async function h() {
			let e = await t.session.optimizeNode(n.value);
			if (e) for (let t of e.candidates || []) Number(t.delay) > 0 && (i.value[t.name] = t.delay);
		}
		return (t, i) => (U(), W("section", Jf, [
			K("header", Yf, [
				i[2] ||= K("h2", null, "线路", -1),
				K("span", Xf, F(s.value.length) + " 条", 1),
				K("button", {
					class: "btn en-action btn--secondary",
					"data-optimize": "",
					disabled: !!e.session.busy || !s.value.length,
					onClick: h
				}, [q(z(zc), { size: 13 }), J(F(e.session.busy === "proxy.optimize" ? "测速中…" : "选择最快"), 1)], 8, Zf)
			]),
			a.value.length > 1 ? (U(), W("div", Qf, [(U(!0), W(H, null, V(a.value, ([e]) => (U(), W("button", {
				key: e,
				class: P({ active: n.value === e }),
				"aria-pressed": n.value === e,
				onClick: (t) => n.value = e
			}, F(e), 11, $f))), 128))])) : Y("", !0),
			r.value || o.value?.all?.length > 8 ? B((U(), W("input", {
				key: 1,
				"onUpdate:modelValue": i[0] ||= (e) => r.value = e,
				type: "search",
				onKeydown: i[1] ||= Ts(Cs((e) => r.value = "", ["prevent", "stop"]), ["esc"]),
				class: "nx2-input",
				placeholder: "搜索线路",
				"aria-label": "搜索线路"
			}, null, 544)), [[Z, r.value]]) : Y("", !0),
			K("div", ep, [(U(!0), W(H, null, V(s.value, (t) => (U(), W("div", {
				key: t,
				class: "nx2-row nx2-row--node"
			}, [K("button", {
				class: "nx2-node-choice",
				"data-node": t,
				"aria-pressed": o.value.now === t,
				disabled: !!e.session.busy,
				onClick: (r) => e.session.selectNode(n.value, t)
			}, [
				K("span", np, [o.value.now === t ? (U(), G(z(ic), {
					key: 0,
					size: 12,
					"stroke-width": 2.4
				})) : Y("", !0)]),
				K("span", rp, F(t === "DIRECT" ? "直接连接" : t === "REJECT" ? "阻止连接" : t), 1),
				d(t) ? (U(), W("span", ip, F(d(t)), 1)) : Y("", !0),
				K("span", ap, [K("i", {
					class: P(p(t)),
					style: ce({ width: `${f(t)}%` })
				}, null, 6)]),
				K("span", op, F(u(t)), 1)
			], 8, tp), e.compact ? Y("", !0) : (U(), W("button", {
				key: 0,
				class: "nx2-icon",
				disabled: !!e.session.busy,
				"aria-label": `测试 ${t} 的延迟`,
				onClick: (e) => m(t)
			}, [q(z(kc), { size: 13 })], 8, sp))]))), 128)), s.value.length ? Y("", !0) : (U(), W("p", cp, F(r.value ? "没有匹配的线路" : e.session.state?.proxy?.running ? "当前分组没有可选线路" : "开启代理后加载线路。"), 1))])
		]));
	}
}, up = {
	class: "nx-panel nx-import",
	"data-profile-import": ""
}, dp = { class: "nx-panel-heading" }, fp = ["aria-label"], pp = { class: "nx-input-with-action" }, mp = ["type", "aria-label"], hp = ["aria-label"], gp = ["disabled"], _p = {
	key: 0,
	class: "nx-help",
	role: "alert"
}, vp = { class: "nx-import-options" }, yp = ["disabled"], bp = ["aria-expanded"], xp = ["aria-label"], Sp = ["disabled"], Cp = {
	__name: "ImportProfile",
	props: { session: {
		type: Object,
		required: !0
	} },
	emits: ["close"],
	setup(e, { expose: t, emit: n }) {
		let r = e, i = n, a = /* @__PURE__ */ R(""), o = /* @__PURE__ */ R(!1), s = /* @__PURE__ */ R(null), c = /* @__PURE__ */ R(null), l = /* @__PURE__ */ R(!1), u = /* @__PURE__ */ R(""), d = /* @__PURE__ */ R(""), f = /* @__PURE__ */ R(!1), p = X(() => !r.session.subscriptionJobReady || r.session.subscriptionJobRunning || !!r.session.subscriptionRequest || !!r.session.busy || f.value);
		async function m(e) {
			if (p.value || (d.value = "", e.subscription != null && !e.subscription) || e.content != null && !e.content.trim()) return;
			let t = await r.session.submitSubscription(e);
			t && t.state !== "failed" && i("close");
		}
		function h() {
			return m({ subscription: a.value.trim() });
		}
		function g(e) {
			e.isComposing || (e.preventDefault(), h());
		}
		async function _(e) {
			let t = e.target.files?.[0];
			if (e.target.value = "", !t || p.value) return;
			if (t.size > 2 * 1024 * 1024) {
				d.value = Q("配置文件不能超过 2 MB");
				return;
			}
			let n;
			f.value = !0;
			try {
				n = await t.text();
			} catch {
				d.value = Q("无法读取配置文件，请重新选择。");
			} finally {
				f.value = !1;
			}
			n?.trim() ? (u.value = n, await m({ content: n })) : n != null && (d.value = Q("配置文件为空"));
		}
		return t({ focus: () => c.value?.focus() }), (e, t) => (U(), W("section", up, [
			K("div", dp, [K("h2", null, [q(z(xc), { size: 17 }), J(F(z(Q)("添加订阅")), 1)]), K("button", {
				class: "btn nx-button btn--quiet nx-icon-button",
				type: "button",
				"aria-label": z(Q)("收起订阅设置"),
				onClick: t[0] ||= (t) => e.$emit("close")
			}, [q(z(Rc), { size: 16 })], 8, fp)]),
			K("form", {
				class: "nx-inline-form",
				onSubmit: Cs(h, ["prevent"])
			}, [K("label", pp, [B(K("input", {
				ref_key: "urlInput",
				ref: c,
				"onUpdate:modelValue": t[1] ||= (e) => a.value = e,
				type: o.value ? "text" : "password",
				class: "nx-input",
				required: "",
				placeholder: "https://…",
				"aria-label": z(Q)("订阅链接"),
				autocomplete: "off",
				onKeydown: Ts(g, ["enter"])
			}, null, 40, mp), [[vs, a.value]]), K("button", {
				class: "btn nx-button btn--quiet nx-icon-button",
				type: "button",
				"aria-label": z(Q)(o.value ? "隐藏订阅链接" : "显示订阅链接"),
				onClick: t[2] ||= (e) => o.value = !o.value
			}, [(U(), G(Ur(o.value ? z(uc) : z(dc)), { size: 16 }))], 8, hp)]), K("button", {
				class: "btn nx-button btn--primary",
				type: "button",
				disabled: p.value || !a.value.trim(),
				onClick: h
			}, F(z(Q)("保存订阅")), 9, gp)], 32),
			d.value ? (U(), W("p", _p, F(d.value), 1)) : Y("", !0),
			K("div", vp, [
				K("button", {
					class: "btn nx-button btn--quiet",
					type: "button",
					disabled: p.value,
					onClick: t[3] ||= (e) => s.value.click()
				}, [q(z(pc), { size: 14 }), J(F(z(Q)("导入配置文件")), 1)], 8, yp),
				K("button", {
					class: "btn nx-button btn--quiet",
					type: "button",
					"aria-expanded": l.value,
					onClick: t[4] ||= (e) => l.value = !l.value
				}, F(z(Q)(l.value ? "收起文本配置" : "粘贴配置文本")), 9, bp),
				K("input", {
					ref_key: "fileInput",
					ref: s,
					type: "file",
					accept: ".yaml,.yml,.txt",
					hidden: "",
					onChange: _
				}, null, 544)
			]),
			l.value ? (U(), W("form", {
				key: 1,
				class: "nx-form",
				onSubmit: t[7] ||= Cs((e) => m({ content: u.value }), ["prevent"])
			}, [B(K("textarea", {
				"onUpdate:modelValue": t[5] ||= (e) => u.value = e,
				class: "nx-input nx-code",
				rows: "7",
				"aria-label": z(Q)("代理配置文本"),
				placeholder: "Mihomo / Clash YAML",
				required: ""
			}, null, 8, xp), [[Z, u.value]]), K("button", {
				class: "btn nx-button btn--secondary",
				type: "button",
				disabled: p.value || !u.value.trim(),
				onClick: t[6] ||= (e) => m({ content: u.value })
			}, F(z(Q)("保存配置")), 9, Sp)], 32)) : Y("", !0)
		]));
	}
}, wp = ["data-subscription-job", "data-job-stage"], Tp = { class: "nx-sub-job__head" }, Ep = { role: "status" }, Dp = { class: "nx-sub-job__actions" }, Op = ["disabled"], kp = ["disabled"], Ap = {
	key: 0,
	class: "nx-sub-job__bytes"
}, jp = [
	"value",
	"max",
	"aria-label"
], Mp = {
	key: 0,
	"data-subscription-bytes": ""
}, Np = {
	key: 1,
	"data-subscription-bytes": ""
}, Pp = { class: "nx-sub-job__detail" }, Fp = {
	key: 1,
	class: "nx-sub-job__detail",
	role: "alert"
}, Ip = {
	key: 2,
	class: "nx-sub-job__detail",
	role: "alert"
}, Lp = {
	__name: "SubscriptionJobStatus",
	props: { session: {
		type: Object,
		required: !0
	} },
	emits: ["edit"],
	setup(t, { emit: n }) {
		let r = t, i = n, a = X(() => r.session.subscriptionJob), o = {
			select_route: "正在选择线路",
			connecting: "正在连接订阅服务器",
			receiving: "正在接收订阅",
			validating: "正在检查配置",
			saving: "正在保存订阅",
			starting: "正在启动代理",
			done: "正在确认结果"
		}, s = X(() => Math.max(0, Number(a.value?.received_bytes) || 0)), c = X(() => Number(a.value?.total_bytes) > 0 ? Number(a.value.total_bytes) : null), l = X(() => a.value?.stage === "receiving"), u = X(() => c.value ? Math.min(100, Math.floor(s.value * 100 / c.value)) : null), d = X(() => a.value?.can_cancel ?? [
			"select_route",
			"connecting",
			"receiving",
			"validating"
		].includes(a.value?.stage)), f = X(() => a.value ? a.value.state === "running" ? Q(o[a.value.stage] || "正在处理订阅") : a.value.state === "failed" ? Q(a.value.saved ? "订阅已保存，代理启动失败" : "订阅未更新") : a.value.state === "cancelled" ? Q("订阅任务已取消") : Q(a.value.running ? "订阅已更新，代理已启动" : "订阅已保存") : Q(r.session.subscriptionRequest ? "正在提交订阅任务" : "订阅状态暂不可用"));
		return (n, r) => a.value || t.session.subscriptionRequest || t.session.subscriptionJobError ? (U(), W("section", {
			key: 0,
			class: "nx-sub-job",
			"aria-label": "订阅任务",
			"data-subscription-job": a.value?.state || "submitting",
			"data-job-stage": a.value?.stage
		}, [
			K("div", Tp, [K("strong", Ep, F(f.value), 1), K("div", Dp, [a.value?.state === "running" && d.value ? (U(), W("button", {
				key: 0,
				type: "button",
				class: "btn btn--ghost",
				disabled: !!t.session.subscriptionRequest,
				onClick: r[0] ||= (e) => t.session.cancelSubscriptionJob(a.value.id)
			}, F(z(Q)("取消任务")), 9, Op)) : a.value?.state === "failed" && a.value.can_retry ? (U(), W("button", {
				key: 1,
				type: "button",
				class: "btn btn--secondary",
				disabled: !!t.session.subscriptionRequest,
				onClick: r[1] ||= (e) => t.session.retrySubscriptionJob(a.value.id)
			}, F(z(Q)("重试")), 9, kp)) : a.value?.state === "failed" ? (U(), W("button", {
				key: 2,
				type: "button",
				class: "btn btn--ghost",
				onClick: r[2] ||= (e) => i("edit")
			}, F(z(Q)("检查订阅地址")), 1)) : Y("", !0)])]),
			a.value?.state === "running" ? (U(), W(H, { key: 0 }, [l.value ? (U(), W("div", Ap, [K("progress", {
				class: "nx-sub-progress",
				value: c.value ? Math.min(s.value, c.value) : void 0,
				max: c.value || 1,
				"aria-label": z(Q)("订阅下载进度")
			}, null, 8, jp), c.value ? (U(), W("span", Mp, F(z(e)(s.value)) + " / " + F(z(e)(c.value)) + " · " + F(u.value) + "%", 1)) : (U(), W("span", Np, F(z(Q)("已接收 {size}，总量未知", { size: z(e)(s.value) })), 1))])) : Y("", !0), K("p", Pp, F(z(Q)("可离开此页，任务会在后台继续。")), 1)], 64)) : a.value?.state === "failed" ? (U(), W("p", Fp, F(a.value.error?.message || z(Q)("操作未完成，请检查后重试。")), 1)) : Y("", !0),
			t.session.subscriptionJobError ? (U(), W("p", Ip, [J(F(z(Q)(t.session.subscriptionJobError)) + " ", 1), K("button", {
				type: "button",
				class: "btn btn--ghost",
				onClick: r[3] ||= (e) => t.session.refreshSubscriptionJob()
			}, F(z(Q)("重新读取")), 1)])) : Y("", !0)
		], 8, wp)) : Y("", !0);
	}
}, Rp = {
	class: "nx2-page",
	"data-easynet-section": "proxy"
}, zp = {
	class: "nx2-station",
	"data-proxy-connection": ""
}, Bp = { class: "nx2-station-top" }, Vp = { class: "nx2-station-title" }, Hp = { class: "nx2-row-hint" }, Up = { class: "nx2-station-state" }, Wp = {
	key: 0,
	class: "nx2-row nx2-row--cols"
}, Gp = {
	class: "nx2-station",
	"data-proxy-subscription": ""
}, Kp = { class: "nx2-station-top" }, qp = { class: "nx2-station-icon" }, Jp = { class: "nx2-station-title" }, Yp = {
	key: 0,
	class: "nx2-row-hint",
	"data-active-subscription": ""
}, Xp = {
	key: 1,
	class: "nx2-row-hint"
}, Zp = {
	key: 2,
	class: "nx2-row-hint"
}, Qp = ["aria-expanded"], $p = ["aria-expanded"], em = {
	key: 0,
	class: "nx2-rows",
	"data-subscription-list": ""
}, tm = ["data-subscription"], nm = { class: "nx2-row-value" }, rm = { class: "nx2-row-hint" }, im = {
	key: 0,
	class: "nx2-tag is-ok"
}, am = ["disabled", "onClick"], om = ["disabled", "onClick"], sm = {
	__name: "ProxyView",
	props: { session: Object },
	setup(e) {
		let t = e, n = /* @__PURE__ */ R(!1), r = /* @__PURE__ */ R(!1), i = X(() => !!t.session.state?.proxy?.config_saved), a = [
			{
				value: "rule",
				label: "规则模式"
			},
			{
				value: "global",
				label: "全局代理"
			},
			{
				value: "direct",
				label: "全部直连"
			}
		], o = X(() => !!t.session.state?.proxy?.running), s = X(() => !t.session.connectionError && Vc(t.session.state?.proxy)), c = X(() => !!t.session.busy || t.session.subscriptionJobRunning || !!t.session.subscriptionRequest), l = X(() => t.session.state?.subscriptions || []), u = X(() => l.value.find((e) => e.active) || null);
		async function d(e) {
			let n = await t.session.activateSubscription(e.id);
			n && n.state !== "failed" && (r.value = !1);
		}
		async function f(e) {
			await t.session.run("proxy.subscriptions", {
				action: "remove",
				id: e.id
			}, "已删除这条订阅记录");
		}
		return (t, p) => (U(), W("div", Rp, [
			K("section", zp, [
				K("div", Bp, [
					K("span", { class: P(["nx2-station-icon", { "is-on": o.value }]) }, [q(z(Oc), {
						size: 18,
						"stroke-width": 1.8
					})], 2),
					K("span", Vp, [p[7] ||= J("订阅代理 ", -1), K("small", Hp, F(e.session.connectionError ? "状态未知" : s.value ? "已连接" : o.value ? "代理未就绪" : i.value ? "未连接" : "先添加订阅"), 1)]),
					q(Sl, {
						"data-proxy-switch": "",
						label: "代理连接",
						"model-value": o.value,
						disabled: c.value || !i.value || !!e.session.connectionError,
						"onUpdate:modelValue": p[0] ||= (t) => e.session.toggleProxy()
					}, null, 8, ["model-value", "disabled"])
				]),
				K("p", Up, F(o.value ? "关闭后，指定代理的下载会暂停。重新连接后可在下载页继续。" : "开启后可选择节点。不会自动修改 Windows 系统代理。"), 1),
				i.value ? (U(), W("div", Wp, [
					p[8] ||= K("span", { class: "nx2-row-label" }, "模式", -1),
					q(_l, {
						"model-value": e.session.proxy?.mode || "rule",
						options: a,
						disabled: c.value || !s.value,
						"aria-label": "代理模式",
						"data-proxy-mode": "",
						"menu-min-width": 150,
						"onUpdate:modelValue": p[1] ||= (t) => e.session.setMode(t)
					}, null, 8, ["model-value", "disabled"]),
					p[9] ||= K("span", { class: "nx2-row-hint" }, "仅影响送入代理的连接。", -1)
				])) : Y("", !0)
			]),
			K("section", Gp, [
				K("div", Kp, [
					K("span", qp, [q(z(xc), {
						size: 18,
						"stroke-width": 1.8
					})]),
					K("span", Jp, [p[10] ||= J("订阅 ", -1), u.value ? (U(), W("small", Yp, F(u.value.host), 1)) : i.value ? (U(), W("small", Xp, "本地导入的配置")) : (U(), W("small", Zp, "还没有订阅"))]),
					K("button", {
						class: P(["btn en-action", i.value ? "btn--secondary" : "btn--primary"]),
						"aria-expanded": n.value,
						onClick: p[2] ||= (e) => n.value = !n.value
					}, " 添加订阅 ", 10, Qp),
					l.value.length ? (U(), W("button", {
						key: 0,
						class: "btn en-action btn--ghost",
						"data-toggle-subscriptions": "",
						"aria-expanded": r.value,
						onClick: p[3] ||= (e) => r.value = !r.value
					}, " 切换（" + F(l.value.length) + "） ", 9, $p)) : Y("", !0)
				]),
				q(Lp, {
					session: e.session,
					onEdit: p[4] ||= (e) => n.value = !0
				}, null, 8, ["session"]),
				r.value && l.value.length ? (U(), W("div", em, [(U(!0), W(H, null, V(l.value, (e) => (U(), W("div", {
					key: e.id,
					class: "nx2-row nx2-row--cols",
					"data-subscription": e.id
				}, [
					K("span", nm, F(e.host), 1),
					K("span", rm, F(z(Wc)(e.saved_at)), 1),
					e.active ? (U(), W("span", im, "当前")) : Y("", !0),
					K("button", {
						class: "nx2-link",
						disabled: c.value,
						onClick: (t) => d(e)
					}, F(e.active ? "更新" : "切换"), 9, am),
					K("button", {
						class: "nx2-link nx2-bad",
						disabled: c.value,
						onClick: (t) => f(e)
					}, "移除记录", 8, om)
				], 8, tm))), 128))])) : Y("", !0),
				B(q(Cp, {
					session: e.session,
					onClose: p[5] ||= (e) => n.value = !1
				}, null, 8, ["session"]), [[Mo, n.value]])
			]),
			q(lp, {
				session: e.session,
				onImport: p[6] ||= (e) => n.value = !0
			}, null, 8, ["session"])
		]));
	}
}, cm = {
	jp: ["asia", /🇯🇵|日本|東京|东京|大阪|Japan|\bTokyo\b|\bOsaka\b|(?:^|[\s._-])JP(?:[\s._-]|$)/iu],
	sg: ["asia", /🇸🇬|新加坡|狮城|獅城|Singapore|(?:^|[\s._-])SG(?:[\s._-]|$)/iu],
	hk: ["asia", /🇭🇰|香港|Hong[\s-]?Kong|(?:^|[\s._-])HK(?:[\s._-]|$)/iu],
	us: ["america", /🇺🇸|美国|美國|洛杉矶|洛杉磯|纽约|紐約|西雅图|西雅圖|United States|Los Angeles|New York|Seattle|(?:^|[\s._-])US(?:[\s._-]|$)/iu]
}, lm = {
	asia: /🇨🇳|🇹🇼|🇰🇷|🇲🇾|🇹🇭|🇻🇳|🇮🇳|中国|中國|台灣|台湾|韩国|韓國|首尔|首爾|马来西亚|馬來西亞|泰国|泰國|越南|印度|Taiwan|Seoul|Korea|Malaysia|Thailand|Vietnam|India/iu,
	america: /🇨🇦|🇲🇽|🇧🇷|加拿大|多伦多|多倫多|温哥华|溫哥華|墨西哥|巴西|Canada|Toronto|Vancouver|Mexico|Brazil/iu
};
function um(e) {
	let t = String(e || "");
	for (let [e, [n, r]] of Object.entries(cm)) if (r.test(t)) return {
		flag: e,
		region: n
	};
	for (let [e, n] of Object.entries(lm)) if (n.test(t)) return {
		flag: null,
		region: e
	};
	return {
		flag: null,
		region: null
	};
}
function dm(e, t) {
	return Object.entries(e || {}).filter(([, e]) => e?.type === "Selector" && Array.isArray(e.all)).sort(([e], [n]) => (Number(n === "GLOBAL") - Number(e === "GLOBAL")) * (t === "global" ? 1 : -1));
}
function fm(e, t) {
	let n = t, r = /* @__PURE__ */ new Set();
	for (; typeof n == "string" && n && !r.has(n) && r.size < 16;) {
		r.add(n);
		let t = e?.[n]?.now;
		if (typeof t != "string" || !t) return n;
		n = t;
	}
	return null;
}
function pm(e, t, n = {}) {
	let r = t, i = /* @__PURE__ */ new Set();
	for (; typeof r == "string" && r && !i.has(r) && i.size < 16;) {
		i.add(r);
		let t = e?.[r], a = Number(Object.hasOwn(n, r) ? n[r] : t?.history?.at(-1)?.delay);
		if (Number.isFinite(a) && a > 0) return a;
		r = t?.now;
	}
	return null;
}
function mm(e) {
	return e == null ? 0 : e <= 80 ? 4 : e <= 150 ? 3 : e <= 260 ? 2 : 1;
}
function hm(e) {
	if (typeof e != "number" && (typeof e != "string" || !e.trim())) return null;
	let t = Number(e);
	return Number.isFinite(t) && t >= 0 ? t : null;
}
function gm(e) {
	if (!e?.running || !e.traffic) return null;
	let t = hm(e.traffic.down), n = hm(e.traffic.up);
	return t == null && n == null ? null : {
		down: t,
		up: n
	};
}
function _m(e) {
	let t = Array.isArray(e) ? e : [], n = (e) => typeof e == "string" && !!e && !/^(?:127\.|169\.254\.|0\.0\.0\.0$|::(?:1)?(?:\/\d+)?$|fe80:)/i.test(e), r = (e) => (e.ipv4 || []).find(n) || (e.ipv6 || []).find(n);
	return r(t.find((e) => r(e) && e.gateway?.length) || {}) || r(t.find(r) || {}) || null;
}
function vm({ running: e, mode: t, proxies: n }) {
	if (!e) return {
		type: "offline",
		name: null
	};
	if (t === "direct") return {
		type: "direct",
		name: "DIRECT"
	};
	if (t === "rule") return {
		type: "rule",
		name: null
	};
	if (t !== "global") return {
		type: "pending",
		name: null
	};
	let r = fm(n, n?.GLOBAL?.now);
	return r === "DIRECT" ? {
		type: "direct",
		name: r
	} : r === "REJECT" || r === "REJECT-DROP" ? {
		type: "blocked",
		name: r
	} : r ? {
		type: "node",
		name: r
	} : {
		type: "pending",
		name: null
	};
}
function ym(e) {
	let t = Array.isArray(e) ? e.slice(-30) : [];
	if (!t.some((e, n) => hm(e) !== null && hm(t[n + 1]) !== null)) return null;
	let n = Math.max(1, ...t.map((e) => hm(e) ?? 0)), r = [], i = [];
	for (let e = 0; e <= t.length; e++) {
		let a = hm(t[e]);
		if (a !== null) {
			i.push([640 * e / (t.length - 1), 36 - 31 * a / n]);
			continue;
		}
		if (i.length > 1) {
			let [e, t] = i[0], n = i.slice(1).reduce((e, [t, n], r) => {
				let [a, o] = i[r], s = ((a + t) / 2).toFixed(2);
				return e + " C" + s + "," + o.toFixed(2) + " " + s + "," + n.toFixed(2) + " " + t.toFixed(2) + "," + n.toFixed(2);
			}, "M" + e.toFixed(2) + "," + t.toFixed(2));
			r.push({
				d: n,
				area: n + " L" + i.at(-1)[0].toFixed(2) + ",42 L" + e.toFixed(2) + ",42 Z"
			});
		}
		i = [];
	}
	return r.length ? r : null;
}
//#endregion
//#region ../src/lamtools_core/plugins/bundled/network-exploration/ui/src/proxy-flags/flags.mjs
var bm = "<svg xmlns=\"http://www.w3.org/2000/svg\" id=\"flag-icons-jp\" viewBox=\"0 0 640 480\">\n  <defs>\n    <clipPath id=\"jp-a\">\n      <path fill-opacity=\".7\" d=\"M-88 32h640v480H-88z\"/>\n    </clipPath>\n  </defs>\n  <g fill-rule=\"evenodd\" stroke-width=\"1pt\" clip-path=\"url(#jp-a)\" transform=\"translate(88 -32)\">\n    <path fill=\"#fff\" d=\"M-128 32h720v480h-720z\"/>\n    <circle cx=\"523.1\" cy=\"344.1\" r=\"194.9\" fill=\"#bc002d\" transform=\"translate(-168.4 8.6)scale(.76554)\"/>\n  </g>\n</svg>", xm = "<svg xmlns=\"http://www.w3.org/2000/svg\" id=\"flag-icons-sg\" viewBox=\"0 0 640 480\">\n  <defs>\n    <clipPath id=\"sg-a\">\n      <path fill-opacity=\".7\" d=\"M0 0h640v480H0z\"/>\n    </clipPath>\n  </defs>\n  <g fill-rule=\"evenodd\" clip-path=\"url(#sg-a)\">\n    <path fill=\"#fff\" d=\"M-20 0h720v480H-20z\"/>\n    <path fill=\"#df0000\" d=\"M-20 0h720v240H-20z\"/>\n    <path fill=\"#fff\" d=\"M146 40.2a84.4 84.4 0 0 0 .8 165.2 86 86 0 0 1-106.6-59 86 86 0 0 1 59-106c16-4.6 30.8-4.7 46.9-.2z\"/>\n    <path fill=\"#fff\" d=\"m133 110 4.9 15-13-9.2-12.8 9.4 4.7-15.2-12.8-9.3 15.9-.2 5-15 5 15h15.8zm17.5 52 5 15.1-13-9.2-12.9 9.3 4.8-15.1-12.8-9.4 15.9-.1 4.9-15.1 5 15h16zm58.5-.4 4.9 15.2-13-9.3-12.8 9.3 4.7-15.1-12.8-9.3 15.9-.2 5-15 5 15h15.8zm17.4-51.6 4.9 15.1-13-9.2-12.8 9.3 4.8-15.1-12.9-9.4 16-.1 4.8-15.1 5 15h16zm-46.3-34.3 5 15.2-13-9.3-12.9 9.4 4.8-15.2-12.8-9.4 15.8-.1 5-15.1 5 15h16z\"/>\n  </g>\n</svg>", Sm = "<svg xmlns=\"http://www.w3.org/2000/svg\" xmlns:xlink=\"http://www.w3.org/1999/xlink\" id=\"flag-icons-hk\" viewBox=\"0 0 640 480\">\n  <path fill=\"#EC1B2E\" d=\"M0 0h640v480H0\"/>\n  <path id=\"hk-a\" fill=\"#fff\" d=\"M346.3 103.1C267 98 230.6 201.9 305.6 240.3c-26-22.4-20.6-55.3-10.1-72.4l1.9 1.1c-13.8 23.5-11.2 52.7 11.1 71-12.7-12.3-9.5-39 12.1-48.9s23.6-39.3 16.4-49.1q-14.7-25.6 9.3-38.9M307.9 164l-4.7 7.4-1.8-8.6-8.6-2.3 7.8-4.3-.6-8.9 6.5 6.1 8.3-3.3-3.7 8.1 5.6 6.8z\"/>\n  <use xlink:href=\"#hk-a\" transform=\"rotate(72 312.5 243.5)\"/>\n  <use xlink:href=\"#hk-a\" transform=\"rotate(144 312.5 243.5)\"/>\n  <use xlink:href=\"#hk-a\" transform=\"rotate(216 312.5 243.5)\"/>\n  <use xlink:href=\"#hk-a\" transform=\"rotate(288 312.5 243.5)\"/>\n</svg>", Cm = "<svg xmlns=\"http://www.w3.org/2000/svg\" id=\"flag-icons-us\" viewBox=\"0 0 640 480\">\n  <path fill=\"#bd3d44\" d=\"M0 0h640v480H0\"/>\n  <path stroke=\"#fff\" stroke-width=\"37\" d=\"M0 55.3h640M0 129h640M0 203h640M0 277h640M0 351h640M0 425h640\"/>\n  <path fill=\"#192f5d\" d=\"M0 0h364.8v258.5H0\"/>\n  <marker id=\"us-a\" markerHeight=\"30\" markerWidth=\"30\">\n    <path fill=\"#fff\" d=\"m14 0 9 27L0 10h28L5 27z\"/>\n  </marker>\n  <path fill=\"none\" marker-mid=\"url(#us-a)\" d=\"m0 0 16 11h61 61 61 61 60L47 37h61 61 60 61L16 63h61 61 61 61 60L47 89h61 61 60 61L16 115h61 61 61 61 60L47 141h61 61 60 61L16 166h61 61 61 61 60L47 192h61 61 60 61L16 218h61 61 61 61 60z\"/>\n</svg>", wm = {
	class: "nx-app proxy-workspace",
	"data-easynet-page": "proxy",
	"data-easynet-section": "proxy"
}, Tm = { class: "px-main" }, Em = { class: "px-header" }, Dm = [
	"aria-checked",
	"aria-label",
	"disabled",
	"title"
], Om = ["role"], km = ["aria-label"], Am = ["aria-label"], jm = ["data-route-kind"], Mm = { class: "px-node px-node--client" }, Nm = {
	dir: "auto",
	"data-proxy-local-address": ""
}, Pm = {
	class: "px-dotted",
	"aria-hidden": "true"
}, Fm = ["src"], Im = ["title"], Lm = { "data-proxy-route-sub": "" }, Rm = {
	class: "px-dotted",
	"aria-hidden": "true"
}, zm = { class: "px-node px-node--internet" }, Bm = { class: "px-path-footer" }, Vm = { class: "px-wave" }, Hm = ["aria-label"], Um = ["d", "fill"], Wm = ["d"], Gm = {
	key: 1,
	class: "px-wave-empty"
}, Km = ["aria-label"], qm = ["title"], Jm = { "data-proxy-current-delay": "" }, Ym = { "data-proxy-down": "" }, Xm = { "data-proxy-up": "" }, Zm = { class: "px-lower" }, Qm = { class: "px-card px-node-list" }, $m = { class: "px-nodes-heading" }, eh = ["aria-label"], th = [
	"data-proxy-region",
	"aria-pressed",
	"onClick"
], nh = {
	key: 0,
	class: "px-node-controls"
}, rh = ["placeholder", "aria-label"], ih = { class: "px-node-head" }, ah = { class: "px-node-column" }, oh = [
	"title",
	"aria-label",
	"disabled"
], sh = { class: "px-node-rows" }, ch = [
	"data-node",
	"aria-pressed",
	"disabled",
	"onClick"
], lh = { class: "px-choice-label" }, uh = ["src"], dh = {
	key: 1,
	class: "px-flag px-flag--unknown"
}, fh = ["title"], ph = { key: 0 }, mh = ["title", "aria-label"], hh = { class: "px-check" }, gh = [
	"aria-label",
	"title",
	"disabled",
	"onClick"
], _h = {
	key: 0,
	class: "px-empty",
	role: "status"
}, vh = { class: "px-side" }, yh = { class: "px-card px-mode" }, bh = ["aria-label"], xh = [
	"data-proxy-route-mode",
	"disabled",
	"aria-pressed",
	"onClick"
], Sh = {
	class: "px-card px-subscriptions",
	"data-proxy-subscription": ""
}, Ch = { class: "px-subscription-current" }, wh = { class: "px-subscription-label" }, Th = ["title"], Eh = { key: 0 }, Dh = { key: 1 }, Oh = { key: 2 }, kh = { class: "px-sub-actions" }, Ah = ["aria-expanded"], jh = ["aria-expanded", "disabled"], Mh = {
	key: 0,
	class: "px-sub-list"
}, Nh = { key: 0 }, Ph = { key: 1 }, Fh = ["disabled", "onClick"], Ih = ["disabled", "onClick"], Lh = {
	__name: "ProxyWorkspaceView",
	props: { session: {
		type: Object,
		required: !0
	} },
	setup(t) {
		let n = t, r = /* @__PURE__ */ R(null), i = [
			{
				id: "rule",
				label: "规则",
				icon: bc,
				description: "按规则分流访问流量（推荐）"
			},
			{
				id: "global",
				label: "全局",
				icon: _c,
				description: "送入 Easy Net 的连接统一使用全局线路。"
			},
			{
				id: "direct",
				label: "直连",
				icon: ec,
				description: "送入 Easy Net 的连接直接访问，不经订阅节点。"
			}
		], a = [
			{
				id: "all",
				title: "全部"
			},
			{
				id: "asia",
				title: "亚洲"
			},
			{
				id: "america",
				title: "美洲"
			}
		], o = Object.fromEntries(Object.entries({
			jp: bm,
			sg: xm,
			hk: Sm,
			us: Cm
		}).map(([e, t]) => [e, "data:image/svg+xml," + encodeURIComponent(t)])), s = /* @__PURE__ */ R(!1), c = /* @__PURE__ */ R(!1), l = /* @__PURE__ */ R(""), u = /* @__PURE__ */ R("all"), d = /* @__PURE__ */ R(""), f = /* @__PURE__ */ R(Object.create(null)), p = /* @__PURE__ */ R([]), m = "proxy-speed-" + _r().replace(/[^a-z0-9_-]/gi, ""), h = X(() => n.session.state?.proxy), g = X(() => !!h.value?.config_saved), _ = X(() => !!h.value?.running), v = X(() => ["proxy.start", "proxy.stop"].includes(n.session.busy)), y = X(() => !n.session.connectionError && Vc(h.value)), b = X(() => n.session.subscriptionJobRunning || !!n.session.subscriptionRequest), x = X(() => !!n.session.busy || b.value), S = X(() => n.session.proxy?.proxies || {}), C = X(() => n.session.proxy?.mode || null), w = X(() => dm(S.value, C.value)), T = X(() => w.value.map(([e]) => ({
			value: e,
			label: e
		}))), E = X(() => w.value.find(([e]) => e === l.value)?.[1]);
		Ln([w, C], ([e, t], [, n] = []) => {
			n !== void 0 && n !== t && e.length ? l.value = e[0][0] : e.some(([e]) => e === l.value) || (l.value = e[0]?.[0] || "");
		}, { immediate: !0 }), Ln(l, () => {
			u.value = "all", d.value = "";
		});
		let D = X(() => n.session.state?.subscriptions || []), O = X(() => D.value.find((e) => e.active) || null), ee = X(() => !!d.value || (E.value?.all?.length || 0) > 8), k = X(() => _m(n.session.interfaces)), A = X(() => vm({
			running: y.value,
			mode: C.value,
			proxies: S.value
		})), j = (e) => o[um(e).flag] || null, M = X(() => A.value.type === "node" ? j(A.value.name) : null);
		function te(e) {
			return e === "DIRECT" || e === "REJECT" ? Q(Gc(e)) : e;
		}
		let N = X(() => A.value.name ? te(A.value.name) : Q({
			pending: "正在读取线路…",
			rule: "按规则分流"
		}[A.value.type] || "未连接")), ne = X(() => A.value.type === "node" ? Q("出口 IP 未检测") : Q({
			rule: "连接按目标地址选择线路",
			direct: "不经过订阅节点",
			blocked: "此选中线路会阻止连接",
			pending: "等待代理返回线路信息"
		}[A.value.type] || "开启代理后加载线路")), re = X(() => A.value.type === "node" ? pm(S.value, A.value.name, f.value) : null), ie = X(() => y.value ? gm(h.value) : null), ae = X(() => ym(p.value));
		Ln([
			() => n.session.state,
			_,
			() => h.value?.started_at
		], ([e, t, n], [r, i, a] = []) => {
			if (!t) {
				p.value = [], f.value = Object.create(null);
				return;
			}
			(!i || a !== n) && (p.value = []), e !== r && (p.value = [...p.value, gm(e?.proxy)?.down ?? null].slice(-30));
		}, { immediate: !0 });
		let oe = X(() => (E.value?.all || []).map((e) => {
			let t = fm(S.value, e), n = um(t || e);
			return {
				name: e,
				end: t && t !== e ? t : null,
				...n,
				icon: o[n.flag] || null,
				delay: pm(S.value, e, f.value)
			};
		}).filter((e) => (u.value === "all" || e.region === u.value) && (!d.value.trim() || (e.name + " " + (e.end || "")).toLowerCase().includes(d.value.trim().toLowerCase()))));
		function se(e) {
			if (!e) return "";
			let t = new Date(e);
			return Number.isNaN(t.getTime()) ? "" : new Intl.DateTimeFormat(zs.value, {
				month: "short",
				day: "numeric",
				hour: "2-digit",
				minute: "2-digit"
			}).format(t);
		}
		let ce = X(() => se(O.value?.saved_at)), le = (t) => t == null ? "—" : e(t) + "/s";
		function ue(e) {
			return e == null ? Q("未测速") : Q("按延迟估算，第 {level} 档", { level: mm(e) });
		}
		async function de(e) {
			let t = await n.session.run("proxy.delay", { name: e });
			t?.delay != null && (f.value = {
				...f.value,
				[e]: t.delay
			});
		}
		async function fe() {
			let e = await n.session.optimizeNode(l.value);
			if (!e) return;
			let t = Object.fromEntries((e.candidates || []).filter((e) => Number(e.delay) > 0).map((e) => [e.name, e.delay]));
			f.value = {
				...f.value,
				...t
			};
		}
		async function pe() {
			s.value = !0, await vn(), r.value?.focus();
		}
		async function me(e) {
			let t = await n.session.activateSubscription(e.id);
			t && t.state !== "failed" && (c.value = !1);
		}
		Ln(() => n.session.subscriptionJob, (e, t) => {
			e?.state === "succeeded" && (e.id !== t?.id || t?.state === "running") && (f.value = Object.create(null), p.value = []);
		});
		async function he(e) {
			await n.session.run("proxy.subscriptions", {
				action: "remove",
				id: e.id
			});
		}
		return (e, n) => (U(), W("div", wm, [K("main", Tm, [
			K("header", Em, [K("div", null, [K("h1", null, F(z(Q)("代理")), 1), K("p", null, F(z(Q)("连接由你掌控")), 1)]), K("button", {
				class: P(["px-power", { "is-connected": y.value }]),
				type: "button",
				"data-proxy-switch": "",
				role: "switch",
				"aria-checked": _.value,
				"aria-label": z(Q)("代理连接"),
				disabled: !g.value || x.value || !!t.session.connectionError,
				title: z(Q)("仅控制 Easy Net 本地代理，不会自动修改 Windows 系统代理。"),
				onClick: n[0] ||= (e) => t.session.toggleProxy()
			}, [q(z(Oc), {
				size: 34,
				"stroke-width": 2.2,
				"aria-hidden": "true"
			}), K("b", null, F(z(Q)(t.session.connectionError ? "状态未知" : v.value ? "切换中…" : y.value ? "已连接" : _.value ? "代理未就绪" : "未连接")), 1)], 10, Dm)]),
			t.session.connectionError || t.session.error || t.session.notice ? (U(), W("p", {
				key: 0,
				class: "px-message",
				role: t.session.connectionError || t.session.error ? "alert" : "status"
			}, [J(F(t.session.connectionError ? z(Q)("与服务断开，正在重试。") : t.session.error || t.session.notice) + " ", 1), t.session.connectionError ? (U(), W("button", {
				key: 0,
				type: "button",
				class: "px-text",
				onClick: n[1] ||= (e) => t.session.refresh()
			}, F(z(Q)("立即重试")), 1)) : (U(), W("button", {
				key: 1,
				type: "button",
				class: "px-icon-action",
				"aria-label": z(Q)("关闭提示"),
				onClick: n[2] ||= (e) => (t.session.error = "", t.session.notice = "")
			}, [q(z(Rc), { size: 17 })], 8, km))], 8, Om)) : Y("", !0),
			K("section", {
				class: "px-card px-path",
				"aria-label": z(Q)("代理模式与实时流量")
			}, [K("div", {
				class: "px-flow",
				"data-route-kind": A.value.type
			}, [
				K("div", Mm, [q(z(yc), {
					size: 43,
					"stroke-width": 1.55,
					"aria-hidden": "true"
				}), K("div", null, [K("strong", null, F(z(Q)("本机")), 1), K("small", Nm, F(k.value || z(Q)(t.session.interfacesReady ? "暂无地址" : "正在读取…")), 1)])]),
				K("span", Pm, [(U(), W(H, null, V(6, (e) => K("i", { key: e })), 64)), q(z(oc), {
					size: 20,
					"stroke-width": 3
				})]),
				K("div", { class: P(["px-node px-node--out", { "is-active": A.value.type === "node" }]) }, [M.value ? (U(), W("img", {
					key: 0,
					src: M.value,
					class: "px-path-flag",
					alt: ""
				}, null, 8, Fm)) : (U(), G(z(wc), {
					key: 1,
					size: 38,
					"stroke-width": 1.7,
					"aria-hidden": "true"
				})), K("div", null, [K("strong", {
					title: N.value,
					"data-proxy-route-name": ""
				}, F(N.value), 9, Im), K("small", Lm, F(ne.value), 1)])], 2),
				K("span", Rm, [(U(), W(H, null, V(6, (e) => K("i", { key: e })), 64)), q(z(oc), {
					size: 20,
					"stroke-width": 3
				})]),
				K("div", zm, [q(z(_c), {
					size: 43,
					"stroke-width": 1.65,
					"aria-hidden": "true"
				}), n[10] ||= K("strong", null, "Internet", -1)])
			], 8, jm), K("div", Bm, [K("div", Vm, [ae.value ? (U(), W("svg", {
				key: 0,
				viewBox: "0 0 640 42",
				preserveAspectRatio: "none",
				role: "img",
				"aria-label": z(Q)("代理下载速度波形"),
				"data-proxy-wave": ""
			}, [K("defs", null, [K("linearGradient", {
				id: m,
				x1: "0",
				y1: "0",
				x2: "0",
				y2: "1"
			}, [...n[11] ||= [K("stop", {
				offset: "0",
				"stop-color": "#6b44ff",
				"stop-opacity": ".23"
			}, null, -1), K("stop", {
				offset: "1",
				"stop-color": "#6b44ff",
				"stop-opacity": ".02"
			}, null, -1)]])]), (U(!0), W(H, null, V(ae.value, (e) => (U(), W(H, { key: e.d }, [K("path", {
				d: e.area,
				fill: "url(#" + m + ")"
			}, null, 8, Um), K("path", {
				d: e.d,
				stroke: "#7253f3",
				"stroke-width": "1",
				"vector-effect": "non-scaling-stroke",
				fill: "none"
			}, null, 8, Wm)], 64))), 128))], 8, Hm)) : (U(), W("span", Gm, [q(z(Zs), {
				size: 17,
				"aria-hidden": "true"
			}), J(F(z(Q)(y.value ? "正在收集代理流量…" : "代理未连接，未采样")), 1)]))]), K("div", {
				class: "px-rates",
				"aria-label": z(Q)("实时代理流量")
			}, [
				re.value == null ? Y("", !0) : (U(), W("span", {
					key: 0,
					title: z(Q)("已测速节点的延迟")
				}, [q(z(zc), {
					size: 18,
					"aria-hidden": "true"
				}), K("b", Jm, F(re.value) + " ms", 1)], 8, qm)),
				K("span", null, [q(z($s), {
					size: 22,
					"aria-hidden": "true"
				}), K("b", Ym, F(le(ie.value?.down)), 1)]),
				K("span", null, [q(z(rc), {
					size: 22,
					"aria-hidden": "true"
				}), K("b", Xm, F(le(ie.value?.up)), 1)])
			], 8, Km)])], 8, Am),
			K("div", Zm, [K("section", Qm, [
				K("header", $m, [K("h2", null, F(z(Q)("节点选择")), 1), K("div", {
					class: "px-filters",
					role: "group",
					"aria-label": z(Q)("按节点名称中的地区筛选")
				}, [(U(), W(H, null, V(a, (e) => K("button", {
					key: e.id,
					type: "button",
					"data-proxy-region": e.id,
					"aria-pressed": u.value === e.id,
					onClick: (t) => u.value = e.id
				}, F(z(Q)(e.title)), 9, th)), 64))], 8, eh)]),
				ee.value ? (U(), W("div", nh, [B(K("input", {
					"onUpdate:modelValue": n[3] ||= (e) => d.value = e,
					type: "search",
					placeholder: z(Q)("搜索线路"),
					"aria-label": z(Q)("搜索线路"),
					onKeydown: n[4] ||= Ts(Cs((e) => d.value = "", ["prevent", "stop"]), ["esc"])
				}, null, 40, rh), [[Z, d.value]])])) : Y("", !0),
				K("div", ih, [
					K("div", ah, [K("span", null, F(z(Q)("节点")), 1), w.value.length > 1 ? (U(), G(_l, {
						key: 0,
						class: "px-group-inline",
						"model-value": l.value,
						options: T.value,
						"data-proxy-group": "",
						"aria-label": z(Q)("线路分组"),
						"menu-min-width": 135,
						"onUpdate:modelValue": n[5] ||= (e) => l.value = e
					}, null, 8, [
						"model-value",
						"options",
						"aria-label"
					])) : Y("", !0)]),
					K("span", null, F(z(Q)("延迟")), 1),
					K("span", null, F(z(Q)("信号")), 1),
					E.value?.all?.length ? (U(), W("button", {
						key: 0,
						type: "button",
						class: "px-icon-action",
						"data-optimize": "",
						title: z(Q)(t.session.busy === "proxy.optimize" ? "测速中…" : "选择最快"),
						"aria-label": z(Q)("选择最快"),
						disabled: !y.value || x.value,
						onClick: fe
					}, [q(z(zc), { size: 18 })], 8, oh)) : Y("", !0)
				]),
				K("div", sh, [(U(!0), W(H, null, V(oe.value, (e) => (U(), W("div", {
					key: e.name,
					class: P(["px-choice-row", { "is-selected": E.value?.now === e.name }])
				}, [K("button", {
					class: "px-choice",
					type: "button",
					"data-node": e.name,
					"aria-pressed": E.value?.now === e.name,
					disabled: !y.value || x.value,
					onClick: (n) => t.session.selectNode(l.value, e.name)
				}, [
					K("span", lh, [
						n[12] ||= K("span", { class: "px-radio" }, null, -1),
						e.icon ? (U(), W("img", {
							key: 0,
							class: "px-flag",
							src: e.icon,
							alt: ""
						}, null, 8, uh)) : (U(), W("span", dh, [q(z(_c), {
							size: 15,
							"aria-hidden": "true"
						})])),
						K("span", {
							class: "px-node-title",
							title: e.end ? e.name + " → " + e.end : e.name
						}, [K("strong", null, F(te(e.name)), 1), e.end ? (U(), W("small", ph, F(te(e.end)), 1)) : Y("", !0)], 8, fh)
					]),
					K("span", { class: P(["px-delay", { "px-green": e.delay && e.delay <= 90 }]) }, F(e.delay == null ? z(Q)("未测速") : e.delay + " ms"), 3),
					K("span", {
						class: "px-signal",
						title: ue(e.delay),
						"aria-label": ue(e.delay)
					}, [(U(), W(H, null, V(4, (t) => K("i", {
						key: t,
						class: P({ "is-filled": t <= z(mm)(e.delay) })
					}, null, 2)), 64))], 8, mh),
					K("span", hh, [E.value?.now === e.name ? (U(), G(z(ic), {
						key: 0,
						size: 25,
						"stroke-width": 2.1,
						"aria-hidden": "true"
					})) : Y("", !0)])
				], 8, ch), K("button", {
					type: "button",
					class: P(["px-icon-action px-test-delay", { "px-test-delay--selected": E.value?.now === e.name }]),
					"aria-label": z(Q)("测试 {node} 的延迟", { node: e.name }),
					title: z(Q)("测速"),
					disabled: !y.value || x.value,
					onClick: (t) => de(e.name)
				}, [q(z(kc), { size: 16 })], 10, gh)], 2))), 128)), oe.value.length ? Y("", !0) : (U(), W("p", _h, [J(F(z(Q)(t.session.state ? _.value ? y.value ? t.session.proxyReadError ? t.session.proxyReadError : t.session.proxyLoading || !t.session.proxy ? "正在读取节点…" : u.value !== "all" || d.value ? "没有匹配的线路" : "当前分组没有可选线路" : "代理未就绪" : "开启代理后加载线路" : "正在读取网络状态…")) + " ", 1), y.value && t.session.proxyReadError ? (U(), W("button", {
					key: 0,
					type: "button",
					class: "px-text",
					onClick: n[6] ||= (e) => t.session.loadProxy()
				}, F(z(Q)("重新读取")), 1)) : Y("", !0)]))])
			]), K("div", vh, [K("section", yh, [
				K("h2", null, F(z(Q)("路由模式")), 1),
				K("div", {
					class: "px-modes",
					"data-proxy-mode": "",
					role: "group",
					"aria-label": z(Q)("代理模式")
				}, [(U(), W(H, null, V(i, (e) => K("button", {
					key: e.id,
					type: "button",
					"data-proxy-route-mode": e.id,
					disabled: !y.value || x.value,
					"aria-pressed": C.value === e.id,
					onClick: (n) => t.session.setMode(e.id)
				}, [(U(), G(Ur(e.icon), {
					size: 27,
					"stroke-width": 1.75,
					"aria-hidden": "true"
				})), J(F(z(Q)(e.label)), 1)], 8, xh)), 64))], 8, bh),
				K("p", null, F(z(Q)(i.find((e) => e.id === C.value)?.description || "开启代理后可切换路由模式。")), 1)
			]), K("section", Sh, [
				K("header", null, [q(z(jc), {
					size: 27,
					"aria-hidden": "true"
				}), K("h2", null, F(z(Q)("订阅管理")), 1)]),
				K("div", Ch, [K("div", null, [K("div", wh, [K("strong", null, F(z(Q)("我的订阅")), 1), O.value ? (U(), W("small", {
					key: 0,
					"data-active-subscription": "",
					title: O.value.host
				}, F(O.value.host), 9, Th)) : Y("", !0)]), ce.value ? (U(), W("small", Eh, F(z(Q)("更新于 {time}", { time: ce.value })), 1)) : g.value ? (U(), W("small", Dh, F(z(Q)("本地导入的配置")), 1)) : (U(), W("small", Oh, F(z(Q)("还没有订阅")), 1))]), K("div", kh, [D.value.length ? (U(), W("button", {
					key: 0,
					class: "px-text",
					type: "button",
					"aria-expanded": c.value,
					onClick: n[7] ||= (e) => c.value = !c.value
				}, F(z(Q)("切换")), 9, Ah)) : Y("", !0), K("button", {
					type: "button",
					class: "px-outline",
					"data-proxy-import": "",
					"aria-expanded": s.value,
					disabled: b.value,
					onClick: n[8] ||= (e) => s.value ? s.value = !1 : pe()
				}, F(z(Q)("添加订阅")), 9, jh)])]),
				q(Lp, {
					session: t.session,
					onEdit: pe
				}, null, 8, ["session"]),
				c.value ? (U(), W("ul", Mh, [(U(!0), W(H, null, V(D.value, (e) => (U(), W("li", { key: e.id }, [
					K("b", null, F(e.host), 1),
					e.saved_at ? (U(), W("small", Nh, F(se(e.saved_at)), 1)) : Y("", !0),
					e.active ? (U(), W("span", Ph, F(z(Q)("当前")), 1)) : Y("", !0),
					K("button", {
						class: "px-text",
						type: "button",
						disabled: x.value,
						onClick: (t) => me(e)
					}, F(z(Q)(e.active ? "更新" : "切换")), 9, Fh),
					K("button", {
						class: "px-text",
						type: "button",
						disabled: x.value,
						onClick: (t) => he(e)
					}, F(z(Q)("移除记录")), 9, Ih)
				]))), 128))])) : Y("", !0),
				B(q(Cp, {
					ref_key: "importer",
					ref: r,
					session: t.session,
					onClose: n[9] ||= (e) => s.value = !1
				}, null, 8, ["session"]), [[Mo, s.value]])
			])])])
		])]));
	}
}, Rh = { class: "nx2-page" }, zh = { class: "nx2-group" }, Bh = { class: "nx2-group-head" }, Vh = ["aria-expanded"], Hh = { class: "nx2-table" }, Uh = { class: "nx2-mono" }, Wh = { class: "nx2-mono" }, Gh = { class: "nx2-mono nx2-dim" }, Kh = {
	key: 0,
	class: "nx2-station"
}, qh = { class: "nx2-station-top" }, Jh = { class: "nx2-station-icon" }, Yh = { class: "nx2-form-grid" }, Xh = { class: "nx2-form-actions" }, Zh = ["disabled"], Qh = { class: "nx2-group" }, $h = ["disabled"], eg = {
	key: 0,
	class: "nx2-rows",
	"data-dns-result": ""
}, tg = {
	key: 0,
	class: "nx2-row"
}, ng = { class: "nx2-row-value nx2-mono" }, rg = { class: "nx2-row-hint" }, ig = {
	key: 1,
	class: "nx2-row"
}, ag = { class: "nx2-row-value nx2-mono" }, og = { class: "nx2-row-hint" }, sg = {
	key: 2,
	class: "nx2-empty-line"
}, cg = { class: "nx2-group" }, lg = { class: "nx2-group-head" }, ug = ["aria-expanded"], dg = {
	key: 0,
	class: "nx2-rows"
}, fg = ["onUpdate:modelValue"], pg = ["onClick"], mg = { class: "nx2-actions" }, hg = ["disabled"], gg = ["disabled"], _g = {
	key: 1,
	class: "nx2-note"
}, vg = {
	__name: "NetworkSettings",
	props: { session: Object },
	setup(e) {
		let t = e, n = /* @__PURE__ */ R(!1), r = /* @__PURE__ */ R(""), i = /* @__PURE__ */ R("1.1.1.1,8.8.8.8"), a = /* @__PURE__ */ R("github.com"), o = /* @__PURE__ */ R("system"), s = /* @__PURE__ */ R(null), c = /* @__PURE__ */ R(!1), l = /* @__PURE__ */ R(null), u = /* @__PURE__ */ R(""), d = /* @__PURE__ */ R(null), f = X(() => t.session.interfaces.map((e) => ({
			value: String(e.index),
			label: e.name
		}))), p = [
			{
				value: "system",
				label: "系统 DNS"
			},
			{
				value: "cloudflare",
				label: "Cloudflare"
			},
			{
				value: "google",
				label: "Google"
			}
		], m = [
			{
				value: "DIRECT",
				label: "直接连接"
			},
			{
				value: "PROXY",
				label: "通过代理"
			},
			{
				value: "REJECT",
				label: "阻止连接"
			}
		];
		async function h() {
			s.value = await t.session.run("dns.query", {
				domain: a.value.trim(),
				provider: o.value,
				type: "A"
			});
		}
		async function g() {
			if (!r.value) return;
			let e = await t.session.run("system.apply", {
				kind: "dns",
				interface_index: Number(r.value),
				servers: i.value.split(/[,，]/).map((e) => e.trim()).filter(Boolean)
			}, "DNS 设置已更新");
			if (e && !e.cancelled) {
				n.value = !1;
				let e = await t.session.read("interfaces");
				e && (t.session.interfaces = e.interfaces || []);
			}
		}
		function _() {
			l.value = (t.session.state.rules || []).map((e) => ({ ...e })), c.value = !c.value;
		}
		async function v() {
			await t.session.run("rules.save", {
				revision: t.session.state.revision,
				rules: l.value
			}, "测试规则已保存");
		}
		async function y() {
			d.value = await t.session.run("rules.test", { domain: u.value });
		}
		return (t, b) => (U(), W("div", Rh, [
			K("section", zh, [K("header", Bh, [b[7] ||= K("h2", null, "本机网络", -1), K("button", {
				class: "btn en-action btn--secondary",
				"data-dns-toggle": "",
				"aria-expanded": n.value,
				onClick: b[0] ||= (e) => n.value = !n.value
			}, [q(z(Nc), { size: 14 }), J(F(n.value ? "收起 DNS 修改" : "调整 DNS"), 1)], 8, Vh)]), K("table", Hh, [b[8] ||= K("thead", null, [K("tr", null, [
				K("th", null, "网卡"),
				K("th", null, "地址"),
				K("th", null, "网关"),
				K("th", null, "DNS")
			])], -1), K("tbody", null, [(U(!0), W(H, null, V(e.session.interfaces, (e) => (U(), W("tr", { key: e.index }, [
				K("td", null, F(e.name), 1),
				K("td", Uh, F((e.ipv4 || []).join("、") || "—"), 1),
				K("td", Wh, F((e.gateway || []).join("、") || "—"), 1),
				K("td", Gh, F((e.dns || []).join("、") || "—"), 1)
			]))), 128))])])]),
			n.value ? (U(), W("section", Kh, [
				K("div", qh, [K("span", Jh, [q(z(Nc), { size: 18 })]), b[9] ||= K("span", { class: "nx2-station-title" }, [J("调整 DNS"), K("small", { class: "nx2-row-hint" }, "修改前会保存原设置，可恢复")], -1)]),
				K("div", Yh, [
					K("div", null, [b[10] ||= K("span", null, "网络接口", -1), q(_l, {
						modelValue: r.value,
						"onUpdate:modelValue": b[1] ||= (e) => r.value = e,
						options: f.value,
						placeholder: "选择正在使用的网络",
						"aria-label": "网络接口",
						"data-network-interface": "",
						"menu-min-width": 180
					}, null, 8, ["modelValue", "options"])]),
					K("label", null, [b[11] ||= K("span", null, "DNS 地址（逗号分隔）", -1), B(K("input", {
						"onUpdate:modelValue": b[2] ||= (e) => i.value = e,
						class: "nx2-input",
						placeholder: "1.1.1.1, 8.8.8.8"
					}, null, 512), [[Z, i.value]])]),
					K("div", Xh, [K("button", {
						class: "btn en-action btn--primary",
						"data-dns-apply": "",
						disabled: !!e.session.busy || !r.value,
						onClick: g
					}, "应用", 8, Zh)])
				]),
				b[12] ||= K("p", { class: "nx2-note" }, "之后可在「防护 → 网络设置记录」里恢复原设置。", -1)
			])) : Y("", !0),
			K("section", Qh, [
				b[16] ||= K("header", { class: "nx2-group-head" }, [K("h2", null, "查询网站地址")], -1),
				K("form", {
					class: "nx2-composer nx2-composer--inline",
					onSubmit: Cs(h, ["prevent"])
				}, [
					B(K("input", {
						"onUpdate:modelValue": b[3] ||= (e) => a.value = e,
						class: "nx2-input",
						placeholder: "输入域名",
						"aria-label": "查询域名"
					}, null, 512), [[Z, a.value]]),
					q(_l, {
						modelValue: o.value,
						"onUpdate:modelValue": b[4] ||= (e) => o.value = e,
						options: p,
						"aria-label": "查询方式",
						"data-network-dns-provider": "",
						"menu-min-width": 150
					}, null, 8, ["modelValue"]),
					K("button", {
						class: "btn en-action btn--secondary",
						disabled: !!e.session.busy
					}, [q(z(Mc), { size: 13 }), b[13] ||= J("查询", -1)], 8, $h)
				], 32),
				s.value ? (U(), W("div", eg, [s.value.addresses?.length ? (U(), W("div", tg, [
					b[14] ||= K("span", { class: "nx2-row-label" }, "地址", -1),
					K("span", ng, F(s.value.addresses.join("、")), 1),
					K("span", rg, F(s.value.ms) + " ms", 1)
				])) : s.value.answers?.length ? (U(), W("div", ig, [
					b[15] ||= K("span", { class: "nx2-row-label" }, "记录", -1),
					K("span", ag, F(s.value.answers.slice(0, 4).map((e) => e.data || e.IPAddress || "").join("、")), 1),
					K("span", og, F(s.value.ms) + " ms", 1)
				])) : (U(), W("p", sg, "没有取到解析结果。"))])) : Y("", !0)
			]),
			K("section", cg, [
				K("header", lg, [b[17] ||= K("h2", null, "域名规则测试", -1), K("button", {
					class: "btn en-action btn--ghost",
					"data-rules-edit": "",
					"aria-expanded": c.value,
					onClick: _
				}, F(c.value ? "收起" : "编辑规则"), 9, ug)]),
				b[19] ||= K("p", { class: "nx2-row-hint" }, "仅用于下方匹配测试，不改变实际代理规则。", -1),
				c.value ? (U(), W("div", dg, [(U(!0), W(H, null, V(l.value, (e, t) => (U(), W("div", {
					key: t,
					class: "nx2-row nx2-row--cols"
				}, [
					B(K("input", {
						"onUpdate:modelValue": (t) => e.domain = t,
						class: "nx2-input",
						placeholder: "例如 github.com",
						"aria-label": "规则域名"
					}, null, 8, fg), [[Z, e.domain]]),
					q(_l, {
						modelValue: e.outbound,
						"onUpdate:modelValue": (t) => e.outbound = t,
						options: m,
						"aria-label": "规则出口",
						"data-network-rule-outbound": "",
						"menu-min-width": 140
					}, null, 8, ["modelValue", "onUpdate:modelValue"]),
					K("button", {
						class: "nx2-icon",
						"aria-label": "删除规则",
						onClick: (e) => l.value.splice(t, 1)
					}, [q(z(Rc), { size: 14 })], 8, pg)
				]))), 128)), K("div", mg, [K("button", {
					class: "btn en-action btn--ghost",
					onClick: b[5] ||= (e) => l.value.push({
						domain: "",
						outbound: "DIRECT"
					})
				}, [q(z(Dc), { size: 13 }), b[18] ||= J("添加规则", -1)]), K("button", {
					class: "btn en-action btn--secondary",
					disabled: !!e.session.busy,
					onClick: v
				}, "保存规则", 8, hg)])])) : Y("", !0),
				K("form", {
					class: "nx2-composer nx2-composer--inline",
					onSubmit: Cs(y, ["prevent"])
				}, [B(K("input", {
					"onUpdate:modelValue": b[6] ||= (e) => u.value = e,
					class: "nx2-input",
					placeholder: "输入域名，看看会匹配到哪里",
					"aria-label": "测试规则域名"
				}, null, 512), [[Z, u.value]]), K("button", {
					class: "btn en-action btn--secondary",
					disabled: !!e.session.busy
				}, "测试匹配", 8, gg)], 32),
				d.value ? (U(), W("p", _g, "匹配结果：" + F(d.value.outbound) + "（未应用到系统代理）。", 1)) : Y("", !0)
			])
		]));
	}
}, yg = { class: "nx2-page" }, bg = ["disabled"], xg = { class: "nx2-row-hint" }, Sg = { class: "nx2-group" }, Cg = {
	key: 0,
	class: "nx2-table"
}, wg = ["title"], Tg = {
	key: 0,
	class: "nx2-row-hint"
}, Eg = { class: "nx2-mono" }, Dg = { class: "nx2-mono nx2-dim" }, Og = { class: "nx2-tag" }, kg = {
	key: 1,
	class: "nx2-rows",
	"data-connections-loading": ""
}, Ag = {
	key: 2,
	class: "nx2-empty-line"
}, jg = {
	__name: "ConnectionsView",
	props: { session: Object },
	setup(e) {
		let t = e, n = /* @__PURE__ */ R(""), r = /* @__PURE__ */ R([]), i = /* @__PURE__ */ R(0), a = /* @__PURE__ */ R(150), o = /* @__PURE__ */ R(!0), s = 0;
		async function c() {
			let e = ++s;
			o.value = !0;
			try {
				let o = await t.session.read("connections", { filter: n.value });
				if (e !== s) return;
				o && (r.value = o.connections || [], i.value = o.total ?? r.value.length, a.value = 150);
			} finally {
				e === s && (o.value = !1);
			}
		}
		let l = X(() => r.value.slice(0, a.value));
		function u(e) {
			return {
				Established: "已连接",
				Listen: "监听中",
				Bound: "等待连接",
				TimeWait: "连接结束",
				CloseWait: "正在关闭",
				SynSent: "正在连接"
			}[e] || e;
		}
		return Mr(c), Fr(() => {
			s += 1;
		}), (e, t) => (U(), W("div", yg, [K("form", {
			class: "nx2-composer nx2-composer--inline",
			"data-connections-searchbar": "",
			onSubmit: Cs(c, ["prevent"])
		}, [
			B(K("input", {
				"onUpdate:modelValue": t[0] ||= (e) => n.value = e,
				class: "nx2-input",
				placeholder: "搜索应用、IP 或端口",
				"aria-label": "搜索连接"
			}, null, 512), [[Z, n.value]]),
			K("button", {
				class: "btn en-action btn--secondary",
				disabled: o.value
			}, [q(z(kc), { size: 13 }), t[2] ||= J("刷新", -1)], 8, bg),
			K("span", xg, F(i.value) + " 个连接", 1)
		], 32), K("section", Sg, [l.value.length ? (U(), W("table", Cg, [t[3] ||= K("thead", null, [K("tr", null, [
			K("th", null, "应用"),
			K("th", null, "本地端口"),
			K("th", null, "远端"),
			K("th", null, "协议"),
			K("th", null, "状态")
		])], -1), K("tbody", null, [(U(!0), W(H, null, V(l.value, (e, t) => (U(), W("tr", { key: t }, [
			K("td", { title: e.path || "" }, [K("strong", null, F(e.process || "未知应用"), 1), e.pid ? (U(), W("small", Tg, " PID " + F(e.pid), 1)) : Y("", !0)], 8, wg),
			K("td", Eg, F(e.local_port), 1),
			K("td", Dg, F(e.remote_address ? `${e.remote_address}:${e.remote_port}` : "—"), 1),
			K("td", null, [K("span", Og, F(e.protocol), 1)]),
			K("td", null, [K("span", { class: P(["nx2-tag", { "is-ok": e.state === "Established" }]) }, F(u(e.state)), 3)])
		]))), 128))])])) : o.value ? (U(), W("div", kg, [(U(), W(H, null, V(5, (e) => K("div", {
			key: e,
			class: "nx2-row"
		}, [...t[4] ||= [K("span", { class: "nx2-skeleton-line" }, null, -1)]])), 64))])) : (U(), W("p", Ag, "没有匹配的连接。换个应用名、地址或端口试试。")), r.value.length > a.value ? (U(), W("button", {
			key: 3,
			class: "btn en-action btn--ghost nx2-wide",
			onClick: t[1] ||= (e) => a.value += 150
		}, "再多显示 150 条")) : Y("", !0)])]));
	}
}, Mg = { class: "nx2-page" }, Ng = { class: "nx2-group" }, Pg = { class: "nx2-group-head" }, Fg = {
	key: 0,
	class: "nx2-station"
}, Ig = { class: "nx2-composer nx2-composer--inline" }, Lg = { class: "nx2-rows" }, Rg = { class: "nx2-row nx2-row--cols" }, zg = ["disabled"], Bg = { class: "nx2-row nx2-row--cols" }, Vg = ["disabled"], Hg = {
	key: 1,
	class: "nx2-empty-line"
}, Ug = { class: "nx2-group" }, Wg = { class: "nx2-group-head" }, Gg = { class: "nx2-row-hint" }, Kg = {
	key: 0,
	class: "nx2-rows"
}, qg = { class: "nx2-row-value" }, Jg = {
	key: 0,
	class: "nx2-row-hint"
}, Yg = { class: "nx2-row-hint" }, Xg = ["disabled", "onClick"], Zg = {
	key: 1,
	class: "nx2-empty-line"
}, Qg = {
	__name: "SecurityView",
	props: { session: Object },
	setup(e) {
		let t = e, n = /* @__PURE__ */ R(!1), r = /* @__PURE__ */ R([]), i = /* @__PURE__ */ R(""), a = /* @__PURE__ */ R(!1), o = /* @__PURE__ */ R("8000000"), s = X(() => r.value.map((e) => ({
			value: e.path,
			label: `${e.process} · ${e.path.split("\\").at(-1)}`
		}))), c = [
			{
				value: "8000000",
				label: "1 MB/s"
			},
			{
				value: "40000000",
				label: "5 MB/s"
			},
			{
				value: "80000000",
				label: "10 MB/s"
			}
		], l = X(() => [...t.session.state?.transactions || []].reverse());
		async function u() {
			n.value = !0;
			let e = await t.session.read("connections", {}), i = /* @__PURE__ */ new Set();
			r.value = (e?.connections || []).filter((e) => e.path && !i.has(e.path) && i.add(e.path)).sort((e, t) => (e.process || "").localeCompare(t.process || ""));
		}
		async function d(e) {
			let n = i.value.trim();
			if (!n) {
				t.session.error = "先选择一个应用";
				return;
			}
			await t.session.run("system.apply", {
				kind: e,
				program: n,
				...e === "qos" ? { bits_per_second: Number(o.value) } : {}
			}, e === "qos" ? "已设置应用上传限速" : "已创建应用联网限制");
		}
		function f(e) {
			return {
				proxy: "系统代理",
				dns: "DNS 设置",
				firewall: "应用联网限制",
				qos: "应用上传限速"
			}[e.request?.kind] || "网络设置";
		}
		function p(e) {
			return {
				applied: "正在生效",
				restored: "已恢复",
				prepared: "待核对",
				recovery_required: "需要恢复",
				external_change: "设置已被外部修改",
				failed: "未生效",
				rolled_back: "已撤回"
			}[e] || e;
		}
		return (t, r) => (U(), W("div", Mg, [K("section", Ng, [K("header", Pg, [r[7] ||= K("h2", null, "应用联网", -1), K("button", {
			class: "btn en-action btn--secondary",
			onClick: u
		}, [q(z(Cc), { size: 14 }), r[6] ||= J("选择应用", -1)])]), n.value ? (U(), W("div", Fg, [
			K("div", Ig, [a.value ? B((U(), W("input", {
				key: 0,
				"onUpdate:modelValue": r[0] ||= (e) => i.value = e,
				class: "nx2-input",
				placeholder: "应用 .exe 的完整路径",
				"aria-label": "应用路径"
			}, null, 512)), [[Z, i.value]]) : (U(), G(_l, {
				key: 1,
				modelValue: i.value,
				"onUpdate:modelValue": r[1] ||= (e) => i.value = e,
				options: s.value,
				placeholder: "从当前连接的应用中选择",
				"aria-label": "选择应用",
				"data-network-application": "",
				"menu-min-width": 220
			}, null, 8, ["modelValue", "options"])), K("button", {
				class: "btn en-action btn--ghost",
				onClick: r[2] ||= (e) => {
					a.value = !a.value, i.value = "";
				}
			}, F(a.value ? "从列表选择" : "手动输入路径"), 1)]),
			K("div", Lg, [K("div", Rg, [
				r[9] ||= K("span", { class: "nx2-row-label" }, "阻止联网", -1),
				r[10] ||= K("span", { class: "nx2-row-hint" }, "只对这个应用创建出站防火墙规则", -1),
				K("button", {
					class: "btn en-action btn--secondary",
					disabled: !i.value || !!e.session.busy,
					onClick: r[3] ||= (e) => d("firewall")
				}, [q(z(Fc), { size: 13 }), r[8] ||= J("申请阻止", -1)], 8, zg)
			]), K("div", Bg, [
				r[11] ||= K("span", { class: "nx2-row-label" }, "上传限速", -1),
				q(_l, {
					modelValue: o.value,
					"onUpdate:modelValue": r[4] ||= (e) => o.value = e,
					options: c,
					"aria-label": "应用上传速度上限",
					"data-network-upload-limit": "",
					"menu-min-width": 140
				}, null, 8, ["modelValue"]),
				K("button", {
					class: "btn en-action btn--secondary",
					disabled: !i.value || !!e.session.busy,
					onClick: r[5] ||= (e) => d("qos")
				}, "申请限速", 8, Vg)
			])]),
			r[12] ||= K("p", { class: "nx2-note" }, "这两项可能需要管理员权限，执行前会显示影响范围。", -1)
		])) : (U(), W("p", Hg, "选择一个应用后，可以只对它阻止联网或限制上传。"))]), K("section", Ug, [K("header", Wg, [r[13] ||= K("h2", null, "网络设置记录", -1), K("span", Gg, F(l.value.length) + " 条", 1)]), l.value.length ? (U(), W("div", Kg, [(U(!0), W(H, null, V(l.value, (t) => (U(), W("div", {
			key: t.id,
			class: "nx2-row nx2-row--cols",
			"data-transaction": ""
		}, [
			K("span", qg, [J(F(f(t)), 1), t.request?.program ? (U(), W("small", Jg, " · " + F(t.request.program.split("\\").at(-1)), 1)) : Y("", !0)]),
			K("span", { class: P(["nx2-tag", {
				"is-warn": ["external_change", "recovery_required"].includes(t.status),
				"is-ok": t.status === "applied"
			}]) }, F(p(t.status)), 3),
			K("span", Yg, F(z(Wc)(t.time)), 1),
			t.status === "applied" ? (U(), W("button", {
				key: 0,
				class: "nx2-link",
				disabled: !!e.session.busy,
				onClick: (n) => e.session.run("system.restore", { id: t.id }, "已检查并恢复原设置")
			}, "恢复", 8, Xg)) : Y("", !0)
		]))), 128))])) : (U(), W("p", Zg, "还没有修改过系统网络设置。"))])]));
	}
}, $g = { class: "nx2-page" }, e_ = { class: "nx2-group" }, t_ = { class: "nx2-group-head" }, n_ = ["disabled"], r_ = {
	key: 1,
	class: "nx2-rows"
}, i_ = { class: "nx2-row-value" }, a_ = { class: "nx2-row-hint" }, o_ = { class: "nx2-actions" }, s_ = ["disabled", "onClick"], c_ = ["disabled", "onClick"], l_ = {
	key: 2,
	class: "nx2-empty-line"
}, u_ = { class: "nx2-group" }, d_ = { class: "nx2-group-head" }, f_ = {
	key: 0,
	class: "nx2-table",
	"data-device-table": ""
}, p_ = { class: "nx2-mono" }, m_ = { class: "nx2-mono nx2-dim" }, h_ = {
	key: 1,
	class: "nx2-empty-line"
}, g_ = { class: "nx2-group" }, __ = { class: "nx2-row nx2-row--cols" }, v_ = { class: "nx2-group" }, y_ = { class: "nx2-group-head" }, b_ = {
	key: 0,
	class: "nx2-rows"
}, x_ = { class: "nx2-row-value" }, S_ = { class: "nx2-row-hint" }, C_ = {
	key: 1,
	class: "nx2-empty-line"
}, w_ = {
	__name: "AdvancedView",
	props: { session: Object },
	setup(e) {
		let t = e, n = /* @__PURE__ */ R(!1), r = /* @__PURE__ */ R("github.com"), i = /* @__PURE__ */ R("30"), a = /* @__PURE__ */ R(null), o = /* @__PURE__ */ R(String(t.session.state?.settings?.sample_seconds || 5)), s = /* @__PURE__ */ R(!1), c = [
			{
				value: "15",
				label: "每 15 分钟"
			},
			{
				value: "30",
				label: "每 30 分钟"
			},
			{
				value: "60",
				label: "每小时"
			},
			{
				value: "360",
				label: "每 6 小时"
			}
		], l = [
			2,
			5,
			10,
			30
		].map((e) => ({
			value: String(e),
			label: `每 ${e} 秒`
		}));
		async function u(e) {
			if (!(s.value || e === o.value)) {
				s.value = !0;
				try {
					let n = await t.session.run("settings.update", {
						revision: t.session.state.revision,
						settings: { sample_seconds: Number(e) }
					}, "更新频率已保存");
					n && !n.cancelled && (o.value = e);
				} finally {
					s.value = !1;
				}
			}
		}
		async function d(e) {
			return t.session.run("automation.save", {
				revision: t.session.state.revision,
				automations: e
			}, "定时检查已更新");
		}
		async function f() {
			let e = r.value.trim();
			try {
				e.includes("://") && (e = new URL(e).hostname);
			} catch {
				t.session.error = "请输入有效的网址";
				return;
			}
			let a = await d([...t.session.state.automations || [], {
				target: e,
				action: "diagnose",
				enabled: !0,
				interval_minutes: Number(i.value)
			}]);
			a && !a.cancelled && (n.value = !1);
		}
		async function p(e) {
			await d(t.session.state.automations.map((t, n) => ({
				...t,
				...n === e ? { enabled: !t.enabled } : {}
			})));
		}
		async function m(e) {
			await d(t.session.state.automations.filter((t, n) => n !== e));
		}
		async function h(e) {
			let n = await t.session.run("automation.run", {
				index: e,
				dry_run: !0
			});
			n && (t.session.notice = `这条计划会检查 ${n.would_execute?.target || ""}，不会修改网络设置。`);
		}
		async function g() {
			let e = await t.session.run("export");
			if (!e) return;
			let n = URL.createObjectURL(new Blob([JSON.stringify(e, null, 2)], { type: "application/json" })), r = document.createElement("a");
			r.href = n, r.download = "network-reports.json", r.click(), setTimeout(() => URL.revokeObjectURL(n), 1e3);
		}
		async function _() {
			a.value = await t.session.read("lan");
		}
		return (t, d) => (U(), W("div", $g, [
			K("section", e_, [
				K("header", t_, [d[3] ||= K("h2", null, "定时检查", -1), K("button", {
					class: "btn en-action btn--ghost",
					"data-add-schedule": "",
					onClick: d[0] ||= (e) => n.value = !n.value
				}, F(n.value ? "收起" : "新增计划"), 1)]),
				n.value ? (U(), W("form", {
					key: 0,
					class: "nx2-composer nx2-composer--inline",
					onSubmit: Cs(f, ["prevent"])
				}, [
					B(K("input", {
						"onUpdate:modelValue": d[1] ||= (e) => r.value = e,
						class: "nx2-input",
						placeholder: "检查哪个网站",
						"aria-label": "定时检查的网站"
					}, null, 512), [[Z, r.value]]),
					q(_l, {
						modelValue: i.value,
						"onUpdate:modelValue": d[2] ||= (e) => i.value = e,
						options: c,
						"aria-label": "检查间隔",
						"data-network-interval": "",
						"menu-min-width": 140
					}, null, 8, ["modelValue"]),
					K("button", {
						class: "btn en-action btn--primary",
						disabled: !!e.session.busy
					}, "添加计划", 8, n_)
				], 32)) : Y("", !0),
				e.session.state?.automations?.length ? (U(), W("div", r_, [(U(!0), W(H, null, V(e.session.state.automations, (t, n) => (U(), W("div", {
					key: n,
					class: "nx2-row nx2-row--cols",
					"data-schedule-row": ""
				}, [
					q(Sl, {
						size: "sm",
						label: `${t.target} 定时检查`,
						"model-value": t.enabled,
						disabled: !!e.session.busy,
						"onUpdate:modelValue": (e) => p(n)
					}, null, 8, [
						"label",
						"model-value",
						"disabled",
						"onUpdate:modelValue"
					]),
					K("span", i_, F(t.target), 1),
					K("span", a_, "每 " + F(t.interval_minutes) + " 分钟", 1),
					K("span", o_, [K("button", {
						class: "nx2-link",
						disabled: !!e.session.busy,
						onClick: (e) => h(n)
					}, [q(z(Ec), { size: 12 }), d[4] ||= J("试运行", -1)], 8, s_), K("button", {
						class: "nx2-link nx2-bad",
						disabled: !!e.session.busy,
						"aria-label": "删除定时检查",
						onClick: (e) => m(n)
					}, [q(z(Rc), { size: 12 })], 8, c_)])
				]))), 128))])) : (U(), W("p", l_, "还没有定时检查。它只做只读诊断，不会改网络设置。"))
			]),
			K("section", u_, [K("header", d_, [
				d[6] ||= K("h2", null, "局域网设备", -1),
				d[7] ||= K("span", { class: "nx2-row-hint" }, "系统邻居缓存，只读", -1),
				K("button", {
					class: "btn en-action btn--ghost",
					onClick: _
				}, [q(z(Cc), { size: 13 }), d[5] ||= J("查看设备", -1)])
			]), a.value?.devices?.length ? (U(), W("table", f_, [d[8] ||= K("thead", null, [K("tr", null, [
				K("th", null, "地址"),
				K("th", null, "物理地址"),
				K("th", null, "状态")
			])], -1), K("tbody", null, [(U(!0), W(H, null, V(a.value.devices, (e) => (U(), W("tr", { key: e.IPAddress }, [
				K("td", p_, F(e.IPAddress), 1),
				K("td", m_, F(e.LinkLayerAddress || "—"), 1),
				K("td", null, F(e.state || "未知"), 1)
			]))), 128))])])) : (U(), W("p", h_, "点「查看设备」读取系统邻居缓存（不代表都在线）。"))]),
			K("section", g_, [d[11] ||= K("header", { class: "nx2-group-head" }, [K("h2", null, "更新频率")], -1), K("div", __, [
				d[9] ||= K("span", { class: "nx2-row-label" }, "网速采样", -1),
				q(_l, {
					"model-value": o.value,
					options: z(l),
					disabled: !!e.session.busy || s.value,
					"aria-label": "网速采样间隔",
					"data-network-sampling": "",
					"menu-min-width": 140,
					"onUpdate:modelValue": u
				}, null, 8, [
					"model-value",
					"options",
					"disabled"
				]),
				d[10] ||= K("span", { class: "nx2-row-hint" }, "间隔越短数字越及时，开销也越高。", -1)
			])]),
			K("section", v_, [K("header", y_, [d[13] ||= K("h2", null, "活动记录", -1), K("button", {
				class: "btn en-action btn--ghost",
				onClick: g
			}, [q(z(fc), { size: 13 }), d[12] ||= J("导出", -1)])]), e.session.state?.events?.length ? (U(), W("div", b_, [(U(!0), W(H, null, V([...e.session.state.events].reverse().slice(0, 40), (e, t) => (U(), W("div", {
				key: t,
				class: "nx2-row"
			}, [K("span", x_, F(e.message), 1), K("span", S_, F(z(Wc)(e.time)), 1)]))), 128))])) : (U(), W("p", C_, "还没有记录。"))])
		]));
	}
}, T_ = ["data-easynet-section"], E_ = {
	key: 0,
	class: "nx2-settings-tabs",
	"aria-label": "设置分区"
}, D_ = [
	"data-settings-section",
	"aria-current",
	"onClick"
], O_ = { class: "nx2-settings-body" }, k_ = {
	__name: "SettingsView",
	props: {
		session: Object,
		standalone: Boolean,
		section: {
			type: String,
			default: "acceleration"
		},
		sections: {
			type: Array,
			default: () => []
		}
	},
	emits: [
		"navigate",
		"diagnostic",
		"section"
	],
	setup(e, { emit: t }) {
		let n = e, r = t, i = {
			acceleration: zc,
			proxy: _c,
			network: Nc,
			connections: ec,
			security: Pc,
			advanced: Ic
		}, a = {
			acceleration: qf,
			proxy: sm,
			network: vg,
			connections: jg,
			security: Qg,
			advanced: w_
		}, o = X(() => (n.sections || []).map((e) => ({
			...e,
			icon: i[e.id] || Nc
		}))), s = X(() => a[n.section] ? n.section : "acceleration"), c = X(() => a[s.value]);
		return (t, n) => (U(), W("div", {
			class: P(["nx2-page", { "nx2-settings": !e.standalone }]),
			"data-easynet-section": s.value,
			"data-settings-page": ""
		}, [e.standalone ? Y("", !0) : (U(), W("nav", E_, [(U(!0), W(H, null, V(o.value, (e) => (U(), W("button", {
			key: e.id,
			class: P(["nx2-settings-tab", { "is-active": s.value === e.id }]),
			"data-settings-section": e.id,
			"aria-current": s.value === e.id ? "page" : void 0,
			onClick: (t) => r("section", e.id)
		}, [(U(), G(Ur(e.icon), {
			size: 16,
			"stroke-width": 1.7
		})), K("span", null, F(e.title), 1)], 10, D_))), 128))])), K("section", O_, [(U(), G(Ur(c.value), {
			key: s.value,
			session: e.session,
			onNavigate: n[0] ||= (e) => r("navigate", e),
			onDiagnostic: n[1] ||= (e) => r("diagnostic", e)
		}, null, 40, ["session"]))])], 10, T_));
	}
}, A_ = ["data-easynet-page", "aria-busy"], j_ = {
	key: 0,
	class: "nx2-rail"
}, M_ = {
	class: "nx2-brand",
	title: "EasyNet"
}, N_ = { "aria-label": "网络工具" }, P_ = [
	"data-page",
	"aria-current",
	"aria-label",
	"title",
	"onClick"
], F_ = ["aria-current"], I_ = { class: "nx2-main" }, L_ = {
	key: 0,
	class: "download-sr-only"
}, R_ = {
	key: 1,
	class: "nx2-top"
}, z_ = { class: "en-heading" }, B_ = { key: 0 }, V_ = {
	class: "nx2-top-live",
	"aria-label": "实时网络数据"
}, H_ = { key: 0 }, U_ = ["disabled"], W_ = {
	key: 2,
	class: "nx2-banner nx2-banner--error",
	role: "alert"
}, G_ = ["role"], K_ = { class: "nx2-body" }, q_ = {
	key: 1,
	class: "nx2-loading",
	"aria-live": "polite"
}, J_ = "easynet:page", Y_ = {
	__name: "NetworkApp",
	props: { context: {
		type: Object,
		required: !0
	} },
	setup(t) {
		let n = t, r = /* @__PURE__ */ R(null);
		function i(e) {
			r.value = e.detail || null;
		}
		let a = Kc(n.context), o = /* @__PURE__ */ R(null), s = [
			{
				id: "overview",
				title: "概览",
				icon: vc,
				component: ru
			},
			{
				id: "proxy",
				title: "代理",
				icon: _c,
				component: sm
			},
			{
				id: "acceleration",
				title: "加速",
				icon: zc,
				component: qf
			},
			{
				id: "transfer",
				title: "下载",
				icon: lc,
				component: hd
			},
			{
				id: "devices",
				title: "互联",
				icon: wc,
				component: Id
			},
			{
				id: "diagnose",
				title: "诊断",
				icon: Zs,
				component: mf
			}
		], c = {
			id: "settings",
			title: "设置",
			icon: Nc,
			component: k_
		}, l = s, u = [
			{
				id: "network",
				title: "网络与 DNS"
			},
			{
				id: "connections",
				title: "连接"
			},
			{
				id: "security",
				title: "防护"
			},
			{
				id: "advanced",
				title: "高级与记录"
			}
		], d = n.context.pageId, f = [
			"transfer",
			"devices",
			"diagnose",
			"acceleration",
			"proxy",
			"network-dns",
			"connections",
			"security",
			"advanced"
		].includes(d) ? d : null, p = /* @__PURE__ */ R("network"), m = {
			"network-dns": "network",
			network: "network",
			connections: "connections",
			traffic: "connections",
			security: "security",
			advanced: "advanced",
			settings: "network"
		};
		function h() {
			try {
				let e = sessionStorage.getItem(J_);
				return sessionStorage.removeItem(J_), !e || e === "home" ? "overview" : m[e] ? (p.value = m[e], "settings") : s.some((t) => t.id === e) ? e : "overview";
			} catch {
				return "overview";
			}
		}
		let g = /* @__PURE__ */ R(f ? "overview" : h());
		function _(e) {
			return s.some((t) => t.id === e) ? { page: e } : e === "home" ? { page: "overview" } : m[e] ? {
				page: "settings",
				section: m[e]
			} : { page: "overview" };
		}
		function v(e) {
			if (f) {
				n.context.openPage?.(e === "network" ? "network-dns" : e);
				return;
			}
			let t = _(e);
			g.value = t.page, t.section && (p.value = t.section), a.notice = "", a.error = "";
		}
		function y(e) {
			if (e === "proxy" || e === "acceleration") return v(e);
			g.value = "settings", e && (p.value = m[e] || e);
		}
		function b(e) {
			if (f) return;
			let t = e.detail?.page;
			typeof t == "string" && t && v(t);
		}
		let x = f === "network-dns" ? "network" : f, S = X(() => {
			if (f) {
				let e = s.find((e) => e.id === f), t = u.find((e) => e.id === x), n = f === "diagnose" ? "网络检查" : f === "proxy" ? "代理" : e?.title || t?.title;
				return {
					...e || c,
					title: Q(n || c.title)
				};
			}
			return g.value === "settings" ? c : s.find((e) => e.id === g.value) || s[0];
		}), C = {
			overview: "查看当前线路，管理代理和下载。",
			proxy: "为使用代理的连接选择订阅和节点。",
			acceleration: "管理应用内线路和 Windows 代理。",
			devices: "查看局域网设备和可用服务。",
			diagnose: "逐步检查域名解析、连接和网站响应。",
			network: "查看网络信息和 DNS，测试域名匹配。",
			connections: "查看应用正在使用的连接。",
			security: "管理应用的联网权限与限速。",
			advanced: "管理定时检查，查看操作记录。"
		}, w = X(() => C[x || (g.value === "settings" ? p.value : g.value)]);
		function T(e) {
			if (f) {
				v("diagnose");
				return;
			}
			o.value = e, g.value = "diagnose";
		}
		let E = X(() => Number(a.state?.traffic?.download || 0)), D = X(() => Number(a.state?.traffic?.upload || 0)), O = X(() => {
			let e = a.proxy?.proxies?.[a.proxy?.proxies?.Auto?.now] || null;
			return Number(e?.history?.at(-1)?.delay || 0);
		});
		return Mr(() => {
			window.addEventListener("sunday:network-plugin-page", b), f === "transfer" && window.addEventListener("sunday:download-focus", i);
		}), Fr(() => {
			window.removeEventListener("sunday:network-plugin-page", b), window.removeEventListener("sunday:download-focus", i);
		}), (t, n) => z(f) === "proxy" ? (U(), G(Lh, {
			key: 0,
			session: z(a)
		}, null, 8, ["session"])) : (U(), W("div", {
			key: 1,
			class: P(["nx-app nx2", {
				"nx2--direct": z(f),
				"nx2--downloads": z(f) === "transfer"
			}]),
			"data-easynet-page": z(f) || "network",
			"aria-busy": !!z(a).busy
		}, [z(f) ? Y("", !0) : (U(), W("aside", j_, [
			K("div", M_, [q(z(gc), {
				size: 19,
				"stroke-width": 1.8
			}), n[6] ||= K("span", null, "EasyNet", -1)]),
			K("nav", N_, [(U(!0), W(H, null, V(z(l), (e) => (U(), W("button", {
				key: e.id,
				class: P(["nx2-rail-item", { "is-active": g.value === e.id }]),
				"data-page": e.id,
				"aria-current": g.value === e.id ? "page" : void 0,
				"aria-label": e.title,
				title: e.title,
				onClick: (t) => v(e.id)
			}, [(U(), G(Ur(e.icon), {
				size: 18,
				"stroke-width": 1.7
			})), K("span", null, F(e.title), 1)], 10, P_))), 128))]),
			K("button", {
				class: P(["nx2-rail-item nx2-rail-settings", { "is-active": g.value === "settings" }]),
				"data-settings": "",
				"aria-current": g.value === "settings" ? "page" : void 0,
				"aria-label": "设置",
				title: "设置",
				onClick: n[0] ||= (e) => y()
			}, [q(z(Nc), {
				size: 18,
				"stroke-width": 1.7
			}), n[7] ||= K("span", null, "设置", -1)], 10, F_)
		])), K("div", I_, [
			z(f) === "transfer" ? (U(), W("h1", L_, F(S.value.title), 1)) : Y("", !0),
			z(f) === "transfer" ? Y("", !0) : (U(), W("header", R_, [K("div", z_, [K("h1", null, F(S.value.title), 1), w.value ? (U(), W("p", B_, F(z(Q)(w.value)), 1)) : Y("", !0)]), K("div", V_, [
				K("span", null, [n[8] ||= J("↓ ", -1), K("b", null, F(z(e)(E.value)) + "/s", 1)]),
				K("span", null, [n[9] ||= J("↑ ", -1), K("b", null, F(z(e)(D.value)) + "/s", 1)]),
				O.value ? (U(), W("span", H_, [n[10] ||= J("线路 ", -1), K("b", null, F(O.value) + " ms", 1)])) : Y("", !0),
				K("button", {
					class: "nx2-icon",
					disabled: !!z(a).busy,
					"aria-label": "刷新网络状态",
					title: "刷新",
					onClick: n[1] ||= (e) => z(a).refresh()
				}, [q(z(kc), { size: 14 })], 8, U_)
			])])),
			z(a).connectionError ? (U(), W("p", W_, [n[11] ||= J(" 与服务断开，正在重试。", -1), K("button", {
				class: "nx2-link",
				onClick: n[2] ||= (e) => z(a).refresh()
			}, "立即重试")])) : z(a).error || z(a).notice ? (U(), W("p", {
				key: 3,
				class: P(["nx2-banner", { "nx2-banner--error": z(a).error }]),
				role: z(a).error ? "alert" : "status"
			}, [J(F(z(a).error || z(a).notice) + " ", 1), K("button", {
				class: "nx2-icon",
				"aria-label": "关闭提示",
				onClick: n[3] ||= (e) => (z(a).error = "", z(a).notice = "")
			}, [q(z(Rc), { size: 13 })])], 10, G_)) : Y("", !0),
			K("main", K_, [z(a).state ? (U(), G(mo, {
				key: 0,
				name: "nx-page",
				mode: "out-in"
			}, {
				default: An(() => [(U(), G(Ur(S.value.component), Oa({
					key: g.value,
					session: z(a),
					report: o.value,
					section: z(x) || p.value,
					sections: u,
					standalone: !!z(f)
				}, z(f) === "transfer" ? { focus: r.value } : {}, {
					onNavigate: v,
					onDiagnostic: T,
					onSettings: y,
					onSection: n[4] ||= (e) => p.value = e
				}), null, 16, [
					"session",
					"report",
					"section",
					"standalone"
				]))]),
				_: 1
			})) : (U(), W("div", q_, [n[12] ||= K("p", null, "正在读取网络状态…", -1), z(a).connectionError ? (U(), W("button", {
				key: 0,
				class: "nx2-link",
				onClick: n[5] ||= (e) => z(a).refresh()
			}, "重新连接")) : Y("", !0)]))])
		])], 10, A_));
	}
}, X_ = {
	class: "nx-app nx-quick-app",
	"aria-label": "网络快捷操作"
}, Z_ = { class: "nx-pill-list" }, Q_ = {
	class: "nx-pill-icon",
	title: "加速"
}, $_ = [
	"aria-pressed",
	"aria-label",
	"title",
	"disabled"
], ev = {
	class: "nx-pill-icon",
	title: "代理"
}, tv = { class: "nx-node-wrap" }, nv = [
	"aria-pressed",
	"aria-label",
	"title",
	"disabled"
], rv = {
	class: "nx-quick-pill",
	"data-quick": "download"
}, iv = {
	class: "nx-pill-icon",
	title: "下载"
}, av = ["disabled"], ov = {
	key: 0,
	class: "nx-quick-error",
	role: "alert"
}, sv = {
	key: 1,
	class: "nx-quick-note",
	role: "status"
}, cv = {
	__name: "QuickPanel",
	props: { context: Object },
	setup(e) {
		let t = Object.create(e.context);
		t.compact = !0;
		let n = Kc(t), r = /* @__PURE__ */ R(""), i = X(() => !!n.state?.proxy?.config_saved), a = X(() => !!n.state?.proxy?.running), o = X(() => !n.connectionError && Vc(n.state?.proxy)), s = X(() => Object.entries(n.proxy?.proxies || {}).filter(([e, t]) => e !== "GLOBAL" && Array.isArray(t.all) && t.type === "Selector")), c = X(() => s.value[0] || null), l = X(() => c.value?.[1]?.all || []), u = X(() => c.value?.[1]?.now || ""), d = X(() => l.value.map((e) => ({
			value: e,
			label: e === "DIRECT" ? "直接连接" : e
		}))), f = X(() => n.state ? n.accelerated ? "已开启" : "未开启" : "读取中");
		function p(e) {
			window.dispatchEvent(new CustomEvent("sunday:open-plugin-page", { detail: {
				plugin: "easynet",
				id: e
			} }));
		}
		function m() {
			if (!i.value) {
				p("proxy");
				return;
			}
			n.toggleProxy();
		}
		async function h(e) {
			!e || !c.value || e === u.value || await n.selectNode(c.value[0], e);
		}
		async function g() {
			let e = r.value.trim(), t = await n.run("transfer.add", { url: e }, "已添加下载任务");
			!t || t.cancelled || (r.value = "", await n.loadTasks());
		}
		return (e, t) => (U(), W("section", X_, [K("div", Z_, [
			K("div", {
				class: P(["nx-quick-pill", { "is-on": z(n).accelerated }]),
				"data-quick": "acceleration"
			}, [
				K("span", Q_, [q(z(zc), { size: 16 })]),
				K("span", { class: P(["nx-pill-value", { "is-live": z(n).accelerated }]) }, F(f.value), 3),
				K("button", {
					class: P(["nx-mini-action", { "is-on": z(n).accelerated }]),
					"aria-pressed": z(n).accelerated,
					"aria-label": z(n).accelerated ? "关闭加速" : "开启加速",
					title: z(n).accelerated ? "关闭加速" : "开启加速",
					disabled: !!z(n).busy || !z(n).state,
					"data-quick-action": "acceleration",
					onClick: t[0] ||= (e) => z(n).toggleAcceleration()
				}, [q(z(Oc), { size: 14 })], 10, $_)
			], 2),
			K("div", {
				class: P(["nx-quick-pill", { "is-on": o.value }]),
				"data-quick": "proxy"
			}, [
				K("span", ev, [q(z(_c), { size: 16 })]),
				K("div", tv, [q(_l, {
					"model-value": u.value,
					options: d.value,
					disabled: !!z(n).busy || !o.value || !l.value.length,
					placeholder: a.value && !o.value ? "代理未就绪" : "无可用节点",
					"aria-label": "更换节点",
					"data-network-quick-node": "",
					"menu-min-width": 160,
					"onUpdate:modelValue": h
				}, null, 8, [
					"model-value",
					"options",
					"disabled",
					"placeholder"
				])]),
				K("button", {
					class: P(["nx-mini-action", { "is-on": o.value }]),
					"aria-pressed": a.value,
					"aria-label": a.value ? "关闭代理" : "开启代理",
					title: a.value ? "关闭代理" : "开启代理",
					disabled: !!z(n).busy || !z(n).state,
					"data-quick-action": "proxy",
					onClick: m
				}, [q(z(Oc), { size: 14 })], 10, nv)
			], 2),
			K("div", rv, [K("span", iv, [q(z(lc), { size: 16 })]), K("form", {
				class: "nx-download-form",
				onSubmit: Cs(g, ["prevent"])
			}, [B(K("input", {
				"onUpdate:modelValue": t[1] ||= (e) => r.value = e,
				type: "url",
				"aria-label": "下载链接",
				placeholder: "URL",
				required: ""
			}, null, 512), [[Z, r.value]]), K("button", {
				class: P(["nx-mini-action", { "is-ready": r.value.trim() }]),
				disabled: !!z(n).busy || !r.value.trim(),
				"aria-label": "开始下载",
				title: "开始下载"
			}, [q(z(Qs), { size: 14 })], 10, av)], 32)])
		]), z(n).error || z(n).connectionError ? (U(), W("p", ov, F(z(n).error || "暂时无法连接网络服务"), 1)) : z(n).notice ? (U(), W("p", sv, F(z(n).notice), 1)) : Y("", !0)]));
	}
}, lv = ".nx-app.nx2{--nx-accent:var(--theme-control-solid,#b3e9d0);--nx-accent-ink:var(--theme-control-text,#17251e);--sunday-signal:var(--nx-accent);--sunday-signal-ink:var(--nx-accent-ink);--sunday-area-text:var(--nx-text);--sunday-w:38px;--sunday-h:22px;--sunday-thumb:16px;--sunday-travel:16px;--sunday-pad:2px;--radius-sm:6px;--dur-base:.15s;--ease-out:cubic-bezier(.16, 1, .3, 1);--nx2-gap:22px;--nx2-rail:168px;grid-template-columns:var(--nx2-rail) minmax(0, 1fr);background:var(--nx-bg);height:100%;min-height:420px;color:var(--nx-text);display:grid}.nx2-rail{border-right:1px solid var(--nx-line);background:var(--nx-rail);scrollbar-width:none;flex-direction:column;gap:6px;padding:18px 12px 14px;display:flex}.nx2-rail::-webkit-scrollbar{display:none}.nx2-brand{color:var(--nx-accent);letter-spacing:.02em;align-items:center;gap:8px;padding:2px 8px 16px;font-size:12px;font-weight:620;display:flex}.nx2-rail nav{flex-direction:column;gap:2px;display:flex}.nx2-rail-item{corner-shape:var(--sunday-g2-corner,superellipse(2));color:var(--nx-muted);text-align:left;background:0 0;border:0;border-radius:8px;align-items:center;gap:9px;padding:9px 10px;font-size:13px;transition:background .15s,color .15s;display:flex}.nx2-rail-item:hover{background:color-mix(in srgb, var(--nx-text) 6%, transparent);color:var(--nx-text)}.nx2-rail-item.is-active{background:var(--nx-accent);color:var(--nx-accent-ink);font-weight:600}.nx2-rail-settings{margin-top:10px}.nx2-dot{corner-shape:round;background:var(--nx-accent);width:6px;height:6px;box-shadow:0 0 0 3px color-mix(in srgb, var(--nx-accent) 18%, transparent);border-radius:50%;margin:12px 10px 0}.nx2-dot.is-off{background:var(--nx-faint);box-shadow:none}.nx-app.nx2.nx2--direct{grid-template:minmax(0,1fr)/minmax(0,1fr)}.nx2-main{flex-direction:column;min-width:0;display:flex}.nx2-top{border-bottom:1px solid var(--nx-line);flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px 14px;padding:16px 26px;display:flex}.nx2-top h1{clip-path:inset(50%);white-space:nowrap;width:1px;height:1px;position:absolute;overflow:hidden}.nx2-top-live{color:var(--nx-muted);font-variant-numeric:tabular-nums;flex-wrap:wrap;justify-content:flex-end;align-items:center;gap:8px 14px;margin-left:auto;font-size:12px;display:flex}.nx2-top-live b{color:var(--nx-text);font-weight:600}.nx2-banner{border-bottom:1px solid var(--nx-line);background:color-mix(in srgb, var(--nx-accent) 8%, transparent);align-items:center;gap:10px;margin:0;padding:9px 26px;font-size:12px;display:flex}.nx2-banner--error{background:color-mix(in srgb, var(--nx-error) 12%, transparent);color:var(--nx-error)}.nx2-body{flex:1;min-height:0;padding:20px 26px 34px;overflow:auto}.nx2-body>*{width:100%;max-width:1080px;margin-inline:auto}.nx2-page{gap:var(--nx2-gap);flex-direction:column;display:flex}.nx2-loading{color:var(--nx-muted);padding:40px 0;font-size:13px}.nx2-metrics{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:12px;grid-template-columns:repeat(4,minmax(0,1fr));display:grid;overflow:hidden}.nx2-metric{flex-direction:column;gap:4px;min-width:0;padding:13px 16px;display:flex}.nx2-metric+.nx2-metric{border-left:1px solid var(--nx-line)}.nx2-metric>span{color:var(--nx-muted);align-items:center;gap:5px;font-size:11px;display:flex}.nx2-metric>strong{font-variant-numeric:tabular-nums;letter-spacing:-.02em;white-space:nowrap;text-overflow:ellipsis;font-size:18px;font-weight:600;overflow:hidden}.nx2-metric[data-stat=download]>strong{color:var(--nx-accent)}.nx2-group{flex-direction:column;gap:10px;display:flex}.nx2-group-head{align-items:baseline;gap:10px;display:flex}.nx2-group-head h2{letter-spacing:.01em;color:var(--nx-text);font-size:13px;font-weight:620}.nx2-group-head>.nx2-row-hint{flex:1}.nx2-rows{flex-direction:column;display:flex}.nx2-row{border-top:1px solid color-mix(in srgb, var(--nx-line) 70%, transparent);align-items:center;gap:12px;min-width:0;padding:9px 0;font-size:13px;display:flex}.nx2-row:first-child{border-top-color:var(--nx-line)}.nx2-row--cols{grid-template-columns:104px auto minmax(0,1fr);align-items:center;display:grid}.nx2-row--button{width:100%;color:inherit;text-align:left;background:0 0;border-bottom:0;border-left:0;border-right:0}.nx2-row--button:hover{background:color-mix(in srgb, var(--nx-text) 4%, transparent)}.nx2-row-label{width:104px;color:var(--nx-muted);flex:none;font-size:12px}.nx2-row-value{flex:1;min-width:0}.nx2-row-hint{color:var(--nx-faint);min-width:0;font-size:12px}.nx2-row--task{grid-template-columns:minmax(0,1fr) auto 90px;gap:12px;display:grid}.nx2-mini-track{corner-shape:round;background:color-mix(in srgb, var(--nx-text) 12%, transparent);border-radius:999px;height:3px;display:block;overflow:hidden}.nx2-mini-track>span{background:var(--nx-accent);border-radius:inherit;corner-shape:inherit;height:100%;display:block}.nx2-tag{corner-shape:var(--sunday-g2-corner,superellipse(2));border:1px solid var(--nx-line);color:var(--nx-muted);white-space:nowrap;border-radius:999px;align-items:center;gap:4px;padding:1px 7px;font-size:11px;display:inline-flex}.nx2-tag.is-ok{background:color-mix(in srgb, var(--nx-accent) 14%, transparent);color:var(--nx-accent);border-color:#0000}.nx2-tag.is-bad{background:color-mix(in srgb, var(--nx-error) 16%, transparent);color:var(--nx-error);border-color:#0000}.nx2-tag.is-warn{background:color-mix(in srgb, var(--nx-warning) 16%, transparent);color:var(--nx-warning);border-color:#0000}.nx2-note{color:var(--nx-faint);margin:0;font-size:11px;line-height:1.6}.nx2-note--tight{margin-top:-4px}.nx2-empty-line{color:var(--nx-faint);margin:0;padding:6px 0;font-size:12px}.nx2-bad{color:var(--nx-error)}.nx2-dim{color:var(--nx-faint)}.nx2-mono{font-variant-numeric:tabular-nums;font-family:ui-monospace,Cascadia Mono,Consolas,monospace;font-size:12px}.nx2-ellipsis{text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.nx2-wide{justify-content:space-between;width:100%}.nx2-link{color:var(--nx-muted);white-space:nowrap;background:0 0;border:0;align-items:center;gap:4px;padding:2px 0;font-size:12px;display:inline-flex}.nx2-link:hover:not(:disabled){color:var(--nx-accent)}.nx2-icon{corner-shape:var(--sunday-g2-corner,superellipse(2));width:26px;height:26px;color:var(--nx-muted);background:0 0;border:1px solid #0000;border-radius:7px;place-items:center;display:inline-grid}.nx2-icon:hover:not(:disabled){background:color-mix(in srgb, var(--nx-text) 8%, transparent);color:var(--nx-text)}.nx2-actions{flex-wrap:wrap;gap:8px;display:flex}.nx2-input{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-input);min-height:32px;color:var(--nx-text);border-radius:8px;min-width:0;padding:6px 10px;font-size:13px}.nx2-input--lg{min-height:38px;font-size:13px}.nx2-input:focus-visible{outline:1px solid color-mix(in srgb, var(--nx-accent) 70%, transparent);outline-offset:1px}.nx2-composer{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-panel);border-radius:12px;flex-direction:column;gap:10px;padding:16px;display:flex}.nx2-composer.is-dragging{border-color:var(--nx-accent)}.nx2-composer-line{gap:8px;min-width:0;display:flex}.nx2-composer-line>.nx2-input{flex:1;min-width:0}.nx2-composer--inline{background:0 0;border:0;flex-direction:row;padding:0}.nx2-composer--inline>.nx2-input{flex:1}.nx2-save-line{color:var(--nx-muted);flex-wrap:wrap;align-items:center;gap:4px 8px;font-size:12px;display:flex}.nx2-save-line b{color:var(--nx-text);overflow-wrap:anywhere;font-family:ui-monospace,Cascadia Mono,Consolas,monospace;font-size:12px;font-weight:550}.nx2-dir-editor{flex-wrap:wrap;align-items:center;gap:8px;display:flex}.nx2-dir-editor>.nx2-input{flex:1;min-width:200px}.nx2-advanced-toggle{align-self:flex-start}.nx2-form-grid{grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;display:grid}.nx2-form-grid>label,.nx2-form-grid>div{color:var(--nx-muted);flex-direction:column;gap:5px;font-size:11px;display:flex}.nx2-form-actions{justify-content:flex-end}.nx2-radio-row{color:var(--nx-muted);flex-wrap:wrap;gap:14px;font-size:12px;display:flex}.nx2-radio-row label{align-items:center;gap:5px;display:inline-flex}.nx2-toolbar{flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 12px;display:flex}.nx-filter-tabs{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:9px;flex-wrap:wrap;gap:2px;padding:2px;display:flex}.nx-filter-tabs button{white-space:nowrap;corner-shape:var(--sunday-g2-corner,superellipse(2));color:var(--nx-muted);background:0 0;border:0;border-radius:7px;padding:5px 10px;font-size:12px}.nx-filter-tabs button.active{background:color-mix(in srgb, var(--nx-accent) 14%, transparent);color:var(--nx-accent)}.nx2-tasks{flex-direction:column;display:flex}.nx2-task{border-top:1px solid var(--nx-line);flex-direction:column;gap:6px;padding:12px 0;display:flex}.nx2-task-main{align-items:center;gap:8px;min-width:0;display:flex}.nx2-task-name{text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0;font-size:13px;overflow:hidden}.nx2-task-bar{align-items:center;gap:10px;display:flex}.nx2-track{corner-shape:round;background:color-mix(in srgb, var(--nx-text) 12%, transparent);border-radius:999px;flex:1;height:4px;overflow:hidden}.nx2-track>span{border-radius:inherit;corner-shape:inherit;background:var(--nx-accent);height:100%;transition:width .2s;display:block}.nx2-task-pct{text-align:right;width:38px;color:var(--nx-muted);font-variant-numeric:tabular-nums;font-size:11px}.nx2-task-meta{color:var(--nx-faint);flex-wrap:wrap;gap:12px;font-size:11px;display:flex}.nx2-task-actions{flex-wrap:wrap;align-items:center;gap:10px;display:flex}.nx2-task-detail{color:var(--nx-text);flex-wrap:wrap;align-items:center;gap:10px;padding-top:6px;font-size:12px;display:flex}.nx2-table{border-collapse:collapse;width:100%;font-size:12px}.nx2-table th{text-align:left;color:var(--nx-faint);border-bottom:1px solid var(--nx-line);padding:6px 0;font-size:11px;font-weight:500}.nx2-table td{border-bottom:1px solid color-mix(in srgb, var(--nx-line) 60%, transparent);padding:7px 0}.nx2-table td:last-child{white-space:nowrap}.nx2-check{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--nx-accent) 5%, var(--nx-panel));border-radius:12px;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:16px;padding:18px 20px;display:flex}.nx2-check h2{margin-bottom:3px;font-size:15px;font-weight:620}.nx2-verdict{margin:0;font-size:14px;font-weight:600}.nx2-site-result{flex-direction:column;gap:8px;padding-top:6px;display:flex}.nx2-two{gap:var(--nx2-gap);grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);display:grid}@media (width<=900px){.nx2-two{grid-template-columns:1fr}}@media (width<=760px){.nx-app.nx2{grid-template-rows:auto minmax(0,1fr);grid-template-columns:minmax(0,1fr)}.nx2-rail{border-right:0;border-bottom:1px solid var(--nx-line);flex-direction:row;align-items:center;gap:2px;padding:8px 10px;overflow:auto hidden}.nx2-brand{padding:0 6px 0 2px}.nx2-brand span{display:none}.nx2-rail nav{scrollbar-width:none;flex-direction:row;flex:auto;gap:2px;min-width:0;overflow-x:auto}.nx2-rail nav::-webkit-scrollbar{display:none}.nx2-rail-settings{flex:none}.nx2-rail-item{white-space:nowrap;flex-direction:row;flex:none;padding:7px 10px;font-size:12px}.nx2-rail-settings{margin-top:0;margin-left:auto}.nx2-dot{flex:none;margin:0 4px 0 8px}.nx2-top{padding:10px 14px}.nx2-top h1{font-size:16px}.nx2-top-live{gap:10px;font-size:11px}.nx2-top-live>span{white-space:nowrap}.nx2-banner{padding:8px 14px}.nx2-body{padding:12px 14px 26px}.nx2-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.nx2-metric{padding:11px 12px}.nx2-metric>strong{font-size:16px}.nx2-metric:nth-child(3){border-left:0;border-top:1px solid var(--nx-line)}.nx2-metric:nth-child(4){border-top:1px solid var(--nx-line)}.nx2-row--cols{grid-template-columns:auto minmax(0,1fr);align-items:baseline;gap:4px 10px;display:grid}.nx2-row--cols>:nth-child(n+3){grid-column:1/-1}.nx2-row-label{white-space:nowrap;width:auto}.nx2-row--task{grid-template-columns:minmax(0,1fr) auto}.nx2-mini-track{display:none}.nx2-task-actions{gap:8px}.nx2-composer{padding:12px}.nx2-toolbar{flex-direction:column;align-items:flex-start}}.nx2-settings{grid-template-columns:150px minmax(0,1fr);align-items:start;gap:26px;display:grid}.nx2-settings-tabs{flex-direction:column;gap:2px;display:flex;position:sticky;top:0}.nx2-settings-tab{corner-shape:var(--sunday-g2-corner,superellipse(2));color:var(--nx-muted);text-align:left;background:0 0;border:0;border-radius:8px;align-items:center;gap:8px;padding:8px 10px;font-size:12px;display:flex}.nx2-settings-tab:hover{background:color-mix(in srgb, var(--nx-text) 6%, transparent);color:var(--nx-text)}.nx2-settings-tab.is-active{background:var(--nx-accent);color:var(--nx-accent-ink);font-weight:600}.nx2-settings-body{min-width:0}@media (width<=900px){.nx2-settings{grid-template-columns:1fr;gap:12px}.nx2-settings-tabs{flex-flow:wrap;position:static}}.nx-kicker{display:none}.nx-panel{corner-shape:var(--sunday-g2-corner,superellipse(2));background:0 0;border-radius:12px}.nx-section-heading h2{font-size:13px;font-weight:620}.nx-panel-heading{padding-bottom:6px}.nx-view-stack{flex-direction:column;gap:18px;display:flex}.nx-subscribe-actions .nx-button{corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:8px;min-height:32px}@media (width<=620px){.nx2-rail-item{gap:5px;padding:7px;font-size:11px}.nx2-brand,.nx2-dot{display:none}}.nx2-home{gap:16px}.nx2-station{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-panel);border-radius:14px;flex-direction:column;gap:10px;min-width:0;padding:14px 16px;display:flex}.nx2-station-download{align-items:center;gap:10px;min-width:0;display:flex}.nx2-station-download>.nx2-input{flex:1;min-width:0}.nx2-station-icon{corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--nx-text) 7%, transparent);width:34px;height:34px;color:var(--nx-muted);border-radius:10px;flex:0 0 34px;place-items:center;display:grid}.nx2-station-icon.is-on{background:color-mix(in srgb, var(--nx-accent) 16%, transparent);color:var(--nx-accent)}.nx2-station-foot{flex-wrap:wrap;justify-content:space-between;align-items:center;gap:4px 10px;min-width:0;display:flex}.nx2-station-foot>.nx2-row-hint{white-space:normal;overflow-wrap:anywhere;flex:100%;min-width:0}.nx2-station-foot>.nx2-link{margin-left:auto}.nx2-stations{grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;display:grid}.nx2-station-top{align-items:center;gap:10px;display:flex}.nx2-station-title{flex:1;font-size:13px;font-weight:600}.nx2-station-state{color:var(--nx-faint);margin:0;font-size:11px}.nx2-station-add{align-self:flex-start}@media (width<=760px){.nx2-stations{grid-template-columns:1fr}}.nx-app .sunday-switch{align-items:center;gap:8px;display:inline-flex;position:relative}.nx-app .sunday-switch__input{opacity:0;cursor:pointer;width:100%;height:100%;margin:0;position:absolute;inset:0}.nx-app .sunday-switch__track{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--nx-text) 12%, transparent);border-radius:999px;flex:0 0 38px;width:38px;height:22px;transition:background .16s,border-color .16s;display:block;position:relative}.nx-app .sunday-switch__thumb{corner-shape:round;background:color-mix(in srgb, var(--nx-text) 62%, transparent);border-radius:50%;width:16px;height:16px;transition:transform .16s,background .16s;position:absolute;top:2px;left:2px}.nx-app .sunday-switch__input:checked+.sunday-switch__track{border-color:var(--nx-accent);background:var(--nx-accent)}.nx-app .sunday-switch__input:checked+.sunday-switch__track .sunday-switch__thumb{background:var(--nx-accent-ink);transform:translate(16px)}.nx-app .sunday-switch__input:disabled{cursor:default}.nx-app .sunday-switch:has(.sunday-switch__input:disabled){opacity:.5}.nx-app .ui-select-arrow{border-top-color:var(--nx-text)}.nx2-row--node{grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:6px;display:grid}.nx2-node-choice{color:inherit;text-align:left;background:0 0;border:0;grid-template-columns:18px minmax(0,1fr) auto 64px 52px;align-items:center;gap:10px;padding:3px 0;display:grid}.nx2-node-choice[aria-pressed=true]{color:var(--nx-accent)}.nx2-node-check{border:1px solid var(--nx-line);corner-shape:round;width:18px;height:18px;color:var(--nx-accent);border-radius:50%;place-items:center;display:grid}.nx2-node-choice[aria-pressed=true] .nx2-node-check{border-color:var(--nx-accent);background:color-mix(in srgb, var(--nx-accent) 16%, transparent)}.nx2-node-name{text-overflow:ellipsis;white-space:nowrap;font-size:13px;overflow:hidden}.nx2-node-meter{corner-shape:round;background:color-mix(in srgb, var(--nx-text) 12%, transparent);border-radius:999px;height:4px;overflow:hidden}.nx2-node-meter>i{background:var(--nx-accent);height:100%;display:block}.nx2-node-meter>i.is-mid{background:var(--nx-warning)}.nx2-node-meter>i.is-slow{background:var(--nx-error)}.nx2-node-meter>i.is-unknown{background:color-mix(in srgb, var(--nx-text) 24%, transparent)}.nx2-node-ms{text-align:right;color:var(--nx-muted);font-variant-numeric:tabular-nums;font-size:11px}.nx2-skeleton-line{corner-shape:round;background:color-mix(in srgb, var(--nx-text) 10%, transparent);border-radius:6px;width:60%;height:10px;display:block}@media (width<=760px){.nx2-node-choice{grid-template-columns:18px minmax(0,1fr) 56px 48px}.nx2-node-choice>.nx2-row-hint{display:none}}.nx2-tag{justify-self:start;width:fit-content}.nx2-verdict{flex-wrap:wrap;align-items:baseline;gap:4px 8px;display:flex}.nx2-row--action{flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 12px;display:flex}.nx2-row--action>.nx2-row-value{flex:240px;min-width:0}.nx2-save-line>b{flex:240px;order:2}.nx2-save-line>.nx2-link{order:3}.nx2-save-line>.nx2-row-hint{order:4}.nx2-check{background:0 0;gap:12px;padding:14px 16px}.nx2-check h2{align-items:center;gap:8px;font-size:14px;display:flex}.nx2-check .nx2-note{font-size:11px}@media (width<=620px){.nx2-settings-tabs{grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;display:grid}.nx2-settings-tab{justify-content:flex-start}.nx2-check{flex-direction:column;align-items:stretch}.nx2-check>.en-action{justify-content:center;width:100%}}.nx-app .nx-panel-heading{flex-wrap:wrap;align-items:center;gap:10px;display:flex}.nx-app .nx-panel-heading h2{align-items:center;gap:6px;font-size:13px;font-weight:620;display:inline-flex}.nx-app .nx-panel-heading .nx-subtle{color:var(--nx-faint);font-size:11px}@media (width<=620px){.nx2-station-download>.nx2-station-icon{display:none}.nx2-row--task{grid-template-columns:minmax(0,1fr) auto;align-items:center;display:grid}.nx2-row--task>.nx2-mini-track{grid-column:1/-1;display:block}}.nx2-row-label{align-items:center;gap:5px;display:inline-flex}.nx2-row--task{grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:4px 10px;display:grid}.nx2-row--task>.nx2-mini-track{grid-column:1/-1}@media (width<=620px){.nx2-row--task>.nx2-mini-track{display:block}}.nx2-link>.is-open{transform:rotate(90deg)}.nx2-link>svg{transition:transform .15s}.workspace-main.nx-plugin-full{padding:0!important}.workspace-main.nx-plugin-full>.thread-header[data-full-area-header]{display:none}.workspace-main.nx-plugin-full .split-plugin-page{border-radius:0}.workspace-main.nx-plugin-full .split-content-toolbar{display:none}.workspace-main.nx-plugin-full .split-plugin-page__host{padding:0}.workspace-main.nx-plugin-full .plugin-page-instance,.workspace-main.nx-plugin-full .nx-mount{height:100%;min-height:0}.nx-host>.split-content-toolbar{display:none}.nx-host>.split-plugin-page__host{padding:0}.nx-mount{height:min(780px,76vh);min-height:420px}.nx-host .nx-mount{height:100%;min-height:360px}.nx-mount--quick{height:auto!important;min-height:0!important}.nx-app{--nx-bg:var(--theme-main-background,#111416);--nx-rail:color-mix(in srgb, var(--theme-main-background,#111416) 86%, var(--theme-main-text,#e8eeeb));--nx-panel:color-mix(in srgb, var(--theme-main-background,#111416) 92%, var(--theme-main-text,#e8eeeb));--nx-panel-hover:color-mix(in srgb, var(--theme-main-background,#111416) 84%, var(--theme-main-text,#e8eeeb));--nx-input:color-mix(in srgb, var(--theme-main-background,#111416) 78%, var(--theme-main-text,#e8eeeb));--nx-text:var(--theme-main-text,#e8eeeb);--nx-muted:color-mix(in srgb, var(--theme-main-text,#e8eeeb) 62%, transparent);--nx-faint:color-mix(in srgb, var(--theme-main-text,#e8eeeb) 42%, transparent);--nx-line:var(--theme-main-border,color-mix(in srgb, var(--theme-main-text,#e8eeeb) 14%, transparent));--nx-accent:var(--green,#8ae6bf);--nx-accent-ink:color-mix(in srgb, var(--green,#8ae6bf) 18%, #000);--nx-error:var(--red,#ef9c9f);--nx-warning:var(--orange,var(--nx-warning));background:var(--nx-bg);width:100%;height:100%;min-height:360px;color:var(--nx-text);font-family:var(--font-sans,Inter, \"Segoe UI\", \"Microsoft YaHei\", sans-serif);text-align:left;border-radius:0;font-size:13px;line-height:1.5;display:flex;overflow:hidden;container:nx-shell/inline-size}.nx-app *{box-sizing:border-box}.nx-app button,.nx-app input,.nx-app select,.nx-app textarea{font:inherit}.nx-app button{cursor:pointer}.nx-app button:disabled{cursor:default;opacity:.42}.nx-app svg{vertical-align:middle;flex-shrink:0}.nx-app h1,.nx-app h2,.nx-app h3,.nx-app p{margin:0}.nx-app h2{letter-spacing:-.015em;font-size:14px;font-weight:600;line-height:1.5}.nx-app h3{font-size:13px;font-weight:600}.nx-app button:focus-visible,.nx-app a:focus-visible{outline:2px solid var(--nx-accent);outline-offset:3px}.nx-app input:focus-visible,.nx-app textarea:focus-visible,.nx-app select:focus-visible{outline:1px solid color-mix(in srgb, var(--nx-accent) 65%, transparent);outline-offset:1px}.nx-app ::selection{color:var(--nx-text);background:#315846}.nx-sidebar{background:var(--nx-rail);border-right:1px solid var(--nx-line);flex-direction:column;flex:0 0 88px;align-items:stretch;width:88px;padding:22px 12px 16px;display:flex}.nx-brand{color:var(--nx-accent);flex-direction:column;align-items:center;gap:7px;padding-bottom:24px;display:flex}.nx-brand span{letter-spacing:.02em;color:var(--nx-muted);font-size:10px;font-weight:550}.nx-sidebar nav{flex-direction:column;flex:1;gap:5px;min-height:0;display:flex;overflow-y:auto}.nx-nav-item{corner-shape:var(--sunday-g2-corner,superellipse(2));min-height:53px;color:var(--nx-muted);background:0 0;border:0;border-radius:11px;flex-direction:column;justify-content:center;align-items:center;gap:5px;transition:background .16s,color .16s;display:flex;position:relative}.nx-nav-item span{font-size:11px}.nx-nav-item:hover{background:color-mix(in srgb, var(--nx-text) 6%, transparent);color:var(--nx-text)}.nx-nav-item.is-active{background:color-mix(in srgb, var(--nx-accent) 11%, transparent);color:var(--nx-accent)}.nx-nav-item.is-active:before{content:\"\";corner-shape:round;background:var(--nx-accent);border-radius:2px;width:2px;position:absolute;top:13px;bottom:13px;left:0}.nx-nav-divider{background:var(--nx-line);height:1px;margin:14px 8px}.nx-sidebar-foot{color:var(--nx-faint);justify-content:center;align-items:center;gap:6px;margin-top:auto;padding-top:26px;font-size:10px;display:flex}.nx-live-dot{background:var(--nx-accent);corner-shape:round;border-radius:50%;flex:none;width:6px;height:6px;display:inline-block}.nx-live-dot.is-offline{background:var(--nx-faint)}.nx-workspace{flex-direction:column;flex:1;min-width:0;display:flex;overflow:hidden}.nx-header{border-bottom:1px solid var(--nx-line);flex-shrink:0;justify-content:space-between;align-items:center;gap:16px;padding:22px 30px 18px;display:flex}.nx-header h1{letter-spacing:-.035em;font-size:25px;font-weight:620;line-height:1.3}.nx-header p{color:var(--nx-faint);margin-top:5px;font-size:12px}.nx-header-actions{align-items:center;gap:15px;display:flex}.nx-live-label{color:var(--nx-muted);align-items:center;gap:7px;font-size:11px;display:flex}.nx-working{color:var(--nx-muted);font-size:12px}.nx-content{flex:1;min-height:0;padding:20px 30px 30px;overflow:auto}.nx-content>*{width:100%;min-width:0;max-width:1180px;margin-inline:auto}.nx-eyebrow{color:var(--nx-faint);letter-spacing:.18em;margin-bottom:6px;font-size:9px;font-weight:600;display:block}.nx-page-enter-active,.nx-page-leave-active{transition:opacity .18s,transform .18s}.nx-page-enter-from{opacity:0;transform:translateY(6px)}.nx-page-leave-to{opacity:0;transform:translateY(-4px)}.nx-home{flex-direction:column;gap:16px;display:flex}.nx-stat-bar{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-panel);border-radius:16px;grid-template-columns:repeat(4,minmax(0,1fr));display:grid;overflow:hidden}.nx-stat{flex-direction:column;gap:5px;min-width:0;padding:15px 20px;display:flex}.nx-stat+.nx-stat{border-left:1px solid var(--nx-line)}.nx-stat>span{color:var(--nx-muted);align-items:center;gap:6px;font-size:11px;display:flex}.nx-stat>strong{font-variant-numeric:tabular-nums;letter-spacing:-.025em;text-overflow:ellipsis;white-space:nowrap;font-size:20px;font-weight:600;overflow:hidden}.nx-stat[data-stat=download]>strong{color:var(--nx-accent)}.nx-home-grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;display:grid}.nx-quick-card{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-panel);border-radius:18px;flex-direction:column;gap:15px;min-height:236px;padding:20px;transition:border-color .18s;display:flex}.nx-quick-card.is-on{border-color:color-mix(in srgb, var(--nx-accent) 34%, var(--nx-line))}.nx-quick-head{align-items:center;gap:10px;min-width:0;display:flex}.nx-quick-icon{corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-input);width:38px;height:38px;color:var(--nx-muted);border-radius:12px;flex:0 0 38px;place-items:center;display:grid}.nx-route-icon{corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--nx-accent) 12%, transparent);width:38px;height:38px;color:var(--nx-accent);border-radius:12px;flex:0 0 38px;place-items:center;display:grid}.nx-quick-card.is-on .nx-quick-icon{background:color-mix(in srgb, var(--nx-accent) 14%, transparent);color:var(--nx-accent)}.nx-quick-title{flex:1;min-width:0}.nx-quick-title h2{font-size:14px}.nx-quick-title p{color:var(--nx-faint);margin-top:1px;font-size:10px}.nx-quick-state{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));color:var(--nx-muted);white-space:nowrap;border-radius:999px;padding:3px 8px;font-size:10px}.nx-quick-state.is-live{background:color-mix(in srgb, var(--nx-accent) 14%, transparent);color:var(--nx-accent);border-color:#0000}.nx-quick-main{flex-direction:column;gap:3px;min-width:0;display:flex}.nx-quick-main>strong{letter-spacing:-.02em;text-overflow:ellipsis;white-space:nowrap;font-size:16px;font-weight:600;overflow:hidden}.nx-quick-main>p{color:var(--nx-muted);text-overflow:ellipsis;white-space:nowrap;font-size:11px;overflow:hidden}.nx-quick-actions{align-items:center;gap:8px;margin-top:auto;display:flex}.nx-quick-actions>.nx-button:first-child{flex:1;min-height:38px}.nx-quick-link{color:var(--nx-muted);gap:3px;padding-inline:8px;font-size:11px}.nx-quick-actions--stack{flex-direction:column;align-items:stretch;gap:6px}.nx-home-download{gap:8px;min-width:0;display:flex}.nx-home-download>.nx-input{flex:1;min-width:0;min-height:38px}.nx-home-download>.nx-button{border-radius:var(--radius-sm,6px);corner-shape:var(--sunday-g2-corner,superellipse(2));gap:7px;min-height:34px;padding:7px 12px;font-size:12px;font-weight:550;line-height:1.4}.nx-button svg{stroke-width:1.7px}.nx-icon-button{min-width:32px;min-height:32px;padding:6px}.nx-danger-text{color:var(--nx-error)}.nx-actions{flex-wrap:wrap;align-items:center;gap:8px;display:flex}.nx-notice{corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--nx-accent) 9%, var(--nx-panel));color:var(--nx-text);border:1px solid var(--nx-line);border-radius:10px;flex-shrink:0;justify-content:space-between;align-items:center;gap:12px;margin:0 30px 18px;padding:10px 12px;font-size:12px;display:flex}.nx-notice--error{color:var(--nx-error);background:#2e2023;border-color:#4b3037}.nx-notice>span{overflow-wrap:anywhere;min-width:0}.nx-notice .nx-button{color:inherit;flex-shrink:0}.nx-acceleration{background:color-mix(in srgb, var(--nx-accent) 7%, var(--nx-panel));align-items:center;gap:17px;padding:23px 24px;display:flex}.nx-acceleration-icon{corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--nx-accent) 10%, var(--nx-panel));width:52px;height:52px;color:var(--nx-muted);border-radius:16px;flex:0 0 52px;place-items:center;display:grid}.nx-acceleration-icon.is-on{color:var(--nx-accent);background:#294d3a}.nx-acceleration-copy{flex:1;min-width:0}.nx-acceleration-copy h2{align-items:center;gap:10px;font-size:17px;font-weight:600;display:flex}.nx-acceleration-copy p{color:var(--nx-muted);overflow-wrap:anywhere;margin-top:6px;font-size:12px}.nx-badge{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));color:var(--nx-muted);white-space:nowrap;border-radius:6px;padding:2px 7px;font-size:10px;font-weight:450}.nx-badge.is-on{color:var(--nx-accent);background:#233a2d;border-color:#3e5c4a}.nx-acceleration>.nx-button{min-height:39px;padding-inline:16px}.nx-node-toolbar{justify-content:space-between;align-items:center;gap:12px;margin:-2px 0 10px;display:flex}.nx-optimize{white-space:nowrap;margin-left:auto}.nx-node-head-actions{align-items:center;gap:6px;display:flex}.nx-line-groups{flex-wrap:wrap;align-items:center;gap:6px;margin-bottom:12px;display:flex}.nx-line-group{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));color:var(--nx-muted);background:0 0;border-radius:999px;padding:6px 12px;font-size:11px;transition:background .16s,border-color .16s,color .16s}.nx-line-group:hover{background:var(--nx-panel-hover);color:var(--nx-text)}.nx-line-group.is-active{border-color:color-mix(in srgb, var(--nx-accent) 42%, var(--nx-line));background:color-mix(in srgb, var(--nx-accent) 10%, transparent);color:var(--nx-text)}.nx-line-groups .nx-subtle{margin-left:auto}.nx-line-list{flex-direction:column;max-height:430px;margin:0 -8px;display:flex;overflow:auto}.nx-line-row{border-bottom:1px solid var(--nx-line);align-items:center;gap:6px;display:flex}.nx-line-row:last-child{border-bottom:0}.nx-line-choice{corner-shape:var(--sunday-g2-corner,superellipse(2));min-width:0;color:var(--nx-text);text-align:left;background:0 0;border:0;border-radius:10px;flex:1;align-items:center;gap:12px;padding:13px 8px;display:flex}.nx-line-choice:hover{background:var(--nx-panel-hover)}.nx-line-row.is-selected .nx-line-choice{background:color-mix(in srgb, var(--nx-accent) 7%, transparent)}.nx-line-radio{border:1px solid var(--nx-line);corner-shape:round;width:16px;height:16px;color:var(--nx-accent-ink);border-radius:50%;flex:0 0 16px;place-items:center;display:grid}.nx-line-row.is-selected .nx-line-radio{border-color:var(--nx-accent);background:var(--nx-accent)}.nx-line-name{text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0;font-size:13px;overflow:hidden}.nx-line-exit{text-overflow:ellipsis;white-space:nowrap;flex:0 auto;max-width:34%;font-size:11px;overflow:hidden}.nx-line-meter{corner-shape:round;background:var(--nx-line);border-radius:999px;flex:0 0 120px;width:120px;height:4px;overflow:hidden}.nx-line-meter i{border-radius:inherit;corner-shape:inherit;background:var(--nx-accent);height:100%;transition:width .3s;display:block}.nx-line-meter.is-mid i{background:var(--nx-warning)}.nx-line-meter.is-slow i{background:var(--nx-error)}.nx-line-meter.is-unknown i{background:var(--nx-faint)}.nx-line-ms{width:62px;color:var(--nx-muted);font-variant-numeric:tabular-nums;text-align:right;flex:0 0 62px;font-size:11px}.nx-line-refresh{opacity:.35}.nx-line-row:hover .nx-line-refresh,.nx-line-row.is-selected .nx-line-refresh{opacity:1}.nx-node-list{max-height:380px;margin-inline:-8px;overflow:auto}.nx-node-list--compact{max-height:206px}.nx-node{corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:9px;align-items:center;min-width:0;display:flex}.nx-node:hover{background:color-mix(in srgb, var(--nx-text) 4%, transparent)}.nx-node.is-selected{background:#25352b}.nx-node-choice{text-align:left;corner-shape:var(--sunday-g2-corner,superellipse(2));width:100%;min-width:0;min-height:43px;color:var(--nx-text);background:0 0;border:0;border-radius:9px;align-items:center;gap:11px;padding:10px 9px;display:flex}.nx-node-name{text-overflow:ellipsis;white-space:nowrap;flex:1;font-size:13px;overflow:hidden}.nx-node-delay{color:var(--nx-faint);white-space:nowrap;font-variant-numeric:tabular-nums;font-size:11px}.is-selected .nx-node-delay{color:#91b69e}.nx-radio-mark{corner-shape:round;border:1px solid #4d5a52;border-radius:50%;flex-shrink:0;place-items:center;width:16px;height:16px;display:grid}.is-selected .nx-radio-mark{background:var(--nx-accent);border-color:var(--nx-accent);color:var(--nx-accent-ink)}.nx-node-search{margin-bottom:10px}.nx-add-profile{margin-top:13px;padding-inline:4px;font-size:11px}.nx-select-wrap{align-items:center;gap:6px;min-width:0;display:flex;position:relative}.nx-select-wrap select{appearance:none;color:var(--nx-text);outline-offset:3px;cursor:pointer;background:0 0;border:0;max-width:220px;padding:1px 20px 1px 0;font-size:12px}.nx-select-wrap svg{pointer-events:none;color:var(--nx-faint);position:absolute;right:0}.nx-select-wrap option{background:var(--nx-panel);color:var(--nx-text)}.nx-speed{flex-direction:column;padding-bottom:15px;display:flex}.nx-speed-values{flex-wrap:wrap;gap:30px;margin-top:3px;display:flex}.nx-speed-values>span{align-items:center;gap:7px;min-width:0;display:flex}.nx-speed-values strong{letter-spacing:-.025em;font-variant-numeric:tabular-nums;font-size:19px;font-weight:550}.nx-speed-values small{color:var(--nx-faint);padding-top:4px;font-size:10px}.nx-speed-values>span:first-child>svg{color:var(--nx-accent)}.nx-speed-values>span:nth-child(2)>svg{color:var(--blue,#a2b8c6)}.nx-plot{min-height:153px;color:var(--nx-accent);flex:1;margin:17px -6px 0}.nx-plot>svg{width:100%;height:100%;overflow:visible}.nx-chart-grid{stroke:var(--nx-line);stroke-width:1px;fill:none;vector-effect:non-scaling-stroke}.nx-chart-area{stroke:none}.nx-chart-download{stroke:var(--nx-accent);stroke-width:2px;stroke-linejoin:round;stroke-linecap:round;fill:none;vector-effect:non-scaling-stroke}.nx-chart-upload{stroke:var(--blue,#8a9ca5);stroke-width:1.5px;stroke-dasharray:4 5;fill:none;vector-effect:non-scaling-stroke;opacity:.65}.nx-chart-axis{color:var(--nx-faint);justify-content:space-between;gap:10px;margin-top:8px;font-size:10px;display:flex}.nx-chart-wait{height:100%;color:var(--nx-faint);flex-direction:column;justify-content:center;align-items:center;gap:6px;font-size:12px;display:flex}.nx-chart-wait small{color:var(--nx-faint);font-size:11px}.nx-mode-options{flex-direction:column;gap:5px;display:flex}.nx-mode{corner-shape:var(--sunday-g2-corner,superellipse(2));width:100%;color:var(--nx-muted);text-align:left;background:0 0;border:1px solid #0000;border-radius:10px;align-items:center;gap:11px;min-width:0;padding:10px 8px;display:flex}.nx-mode:hover:not(:disabled){background:var(--nx-line)}.nx-mode[aria-checked=true]{color:var(--nx-text);background:#28372d;border-color:#3d5143}.nx-mode>span:nth-child(2){flex:1;gap:3px;min-width:0;display:grid}.nx-mode strong{font-size:12px;font-weight:550}.nx-mode small{color:var(--nx-faint);font-size:10px;line-height:1.5}.nx-mode-dot{corner-shape:round;border:1px solid #5c6c61;border-radius:50%;flex-shrink:0;width:13px;height:13px}.nx-mode[aria-checked=true] .nx-mode-dot{border:4px solid var(--nx-accent)}.nx-modes>.nx-help{margin-top:10px;font-size:11px}.nx-local-info>strong{color:var(--nx-muted);font-size:12px;font-weight:500}.nx-address{font-variant-numeric:tabular-nums;overflow-wrap:anywhere;letter-spacing:-.015em;margin:7px 0 10px;font-size:18px;font-weight:500}.nx-local-info>.nx-button{padding-left:0;font-size:11px}.nx-total>div:not(.nx-panel-heading){justify-content:space-between;align-items:center;gap:12px;margin-top:11px;display:flex}.nx-total>div>span{color:var(--nx-muted);align-items:center;gap:6px;font-size:12px;display:flex}.nx-total strong{font-variant-numeric:tabular-nums;font-size:14px;font-weight:500}.nx-total>.nx-help{color:var(--nx-faint);margin-top:15px;font-size:10px}.nx-input{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-input);width:100%;min-width:0;min-height:38px;color:var(--nx-text);accent-color:var(--nx-accent);border-radius:9px;padding:9px 12px;font-size:12px;line-height:1.5}.nx-input::placeholder{color:#839188;opacity:1}.nx-input option{background:var(--nx-panel);color:var(--nx-text)}.nx-inline-form{align-items:center;gap:10px;min-width:0;display:flex}.nx-inline-form>.nx-shared-select{flex:1;min-width:0}.nx-inline-form>.nx-input{flex:1}.nx-inline-form>.nx-button{flex-shrink:0;min-height:38px}.nx-input-with-icon,.nx-input-with-action{flex:1;align-items:center;min-width:0;display:flex;position:relative}.nx-input-with-icon>svg{color:var(--nx-faint);pointer-events:none;position:absolute;left:12px}.nx-input-with-icon>.nx-input{padding-left:38px}.nx-input-with-action>.nx-input{padding-right:42px}.nx-input-with-action>.nx-button{position:absolute;right:4px}.nx-fit-select{min-width:100px;flex:0 auto!important;width:auto!important}.nx-form{gap:15px;display:grid}.nx-form>.nx-button{justify-self:start}.nx-form-grid{grid-template-columns:1fr 1fr;gap:16px;display:grid}.nx-form-grid>:is(label,.nx-form-field){gap:7px;min-width:0;display:grid}.nx-form-grid>:is(label,.nx-form-field)>span{color:var(--nx-muted);font-size:12px}.nx-code{resize:vertical;font-family:Cascadia Code,Consolas,monospace;font-size:12px;line-height:1.7}.nx-import>.nx-help{margin-bottom:13px}.nx-import-options{flex-wrap:wrap;gap:14px;margin-top:8px;display:flex}.nx-import-options>.nx-button{padding-left:0;font-size:11px}.nx-import>.nx-form{margin-top:12px}.nx-import-running{justify-content:space-between;align-items:center;gap:12px;margin-top:14px;display:flex}.nx-import-running .nx-button{font-size:11px}.nx-import>.nx-help:last-child{margin-top:12px;margin-bottom:0}.nx-site-shortcuts{flex-wrap:wrap;align-items:center;gap:4px;margin-top:8px;display:flex}.nx-site-shortcuts>span{color:var(--nx-faint);margin-right:4px;font-size:10px}.nx-site-shortcuts .nx-button{min-height:27px;padding:4px 6px;font-size:10px}.nx-recent{padding:18px 20px}.nx-recent>.nx-section-heading{margin-bottom:9px}.nx-event{border-bottom:1px solid #252e28;align-items:center;gap:11px;padding:11px 0;font-size:12px;display:flex}.nx-event>svg{color:var(--nx-faint)}.nx-event>span{overflow-wrap:anywhere;flex:1;min-width:0}.nx-event>time{color:var(--nx-faint);white-space:nowrap;font-size:10px}.nx-event:last-child{border-bottom:0;padding-bottom:0}.nx-empty{text-align:center;color:var(--nx-faint);flex-direction:column;justify-content:center;align-items:center;gap:11px;padding:52px 20px;display:flex}.nx-empty>svg{color:#83968a;margin-bottom:3px}.nx-empty>strong{color:var(--nx-text);font-size:14px;font-weight:500}.nx-empty>p{max-width:35ch;color:var(--nx-muted);font-size:12px;line-height:1.7}.nx-empty>.nx-button{margin-top:5px}.nx-empty--small{padding:27px 10px}.nx-empty--small strong{font-size:12px}.nx-empty--small p{font-size:11px}.nx-control-row{align-items:center;gap:15px;display:flex}.nx-control-row--plain{padding:0}.nx-control-icon{corner-shape:var(--sunday-g2-corner,superellipse(2));color:#bfd0c4;background:#28322b;border-radius:11px;flex:0 0 40px;place-items:center;width:40px;height:40px;display:grid}.nx-control-copy{flex:1;min-width:0}.nx-control-copy strong{font-size:13px;font-weight:550}.nx-control-copy p{color:var(--nx-muted);margin-top:4px;font-size:11px;line-height:1.6}.nx-settings-fold{padding-top:3px}.nx-settings-fold>.nx-panel{margin-top:12px}.nx-detail-list{max-width:650px;margin:12px 0}.nx-detail-list>div{border-bottom:1px solid var(--nx-line);color:var(--nx-muted);justify-content:space-between;gap:15px;padding:10px 0;font-size:12px;display:flex}.nx-detail-list>div>span:last-child{align-items:center;gap:5px;display:flex}.nx-detail-list code{color:var(--nx-text);font-size:11px}.nx-download-composer>.nx-inline-form{margin-bottom:5px}.nx-download-stats{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-panel);border-radius:14px;grid-template-columns:repeat(3,minmax(0,1fr));display:grid;overflow:hidden}.nx-download-stats>div{justify-content:space-between;align-items:baseline;gap:10px;padding:12px 18px;display:flex}.nx-download-stats>div+div{border-left:1px solid var(--nx-line)}.nx-download-stats span{color:var(--nx-muted);font-size:11px}.nx-download-stats strong{font-variant-numeric:tabular-nums;font-size:15px;font-weight:600}.nx-download-composer.is-dragging{border-color:color-mix(in srgb, var(--nx-accent) 55%, var(--nx-line));background:color-mix(in srgb, var(--nx-accent) 7%, var(--nx-panel))}.nx-download-options{flex-wrap:wrap;gap:8px 18px;margin:9px 0 4px;display:flex}.nx-download-options>:is(label,.nx-download-option){color:var(--nx-muted);align-items:center;gap:8px;font-size:11px;display:flex}.nx-download-options select{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-input);min-height:30px;color:var(--nx-text);border-radius:8px;padding:4px 8px;font-size:11px}.nx-options-button{padding-left:0;font-size:11px}.nx-download-composer>.nx-form-grid{padding-top:13px}.nx-checkbox{align-self:end;align-items:center;min-height:38px;gap:8px!important;display:flex!important}.nx-checkbox>input{accent-color:var(--nx-accent)}.nx-list-toolbar{justify-content:space-between;align-items:center;gap:12px;display:flex}.nx-filter-tabs{align-items:center;gap:5px;display:flex}.nx-filter-tabs>button{corner-shape:var(--sunday-g2-corner,superellipse(2));min-height:32px;color:var(--nx-muted);background:0 0;border:0;border-radius:8px;align-items:center;gap:7px;padding:6px 10px;font-size:12px;display:flex}.nx-filter-tabs>button.active{color:var(--nx-text);background:#29332c}.nx-filter-tabs>button:hover{background:#242e27}.nx-filter-tabs>button>span{color:var(--nx-faint);font-size:10px}.nx-task-list{padding:0 20px}.nx-download-row{border-bottom:1px solid var(--nx-line);grid-template-columns:40px minmax(0,1fr) auto;align-items:center;column-gap:15px;padding:23px 0;display:grid}.nx-download-row:last-child{border-bottom:0}.nx-file-icon{color:#b3d5bd;corner-shape:var(--sunday-g2-corner,superellipse(2));background:#29352c;border-radius:10px;place-items:center;width:40px;height:45px;display:grid}.nx-download-body{min-width:0}.nx-task-title{justify-content:space-between;align-items:baseline;gap:12px;min-width:0;display:flex}.nx-task-title>strong{text-overflow:ellipsis;white-space:nowrap;font-size:13px;font-weight:500;overflow:hidden}.nx-task-title>span{color:var(--nx-muted);white-space:nowrap;font-size:10px}.nx-progress-track{corner-shape:round;background:#313b34;border-radius:99px;height:4px;margin:10px 0 8px;overflow:hidden}.nx-progress-track>span{background:var(--nx-accent);border-radius:inherit;corner-shape:inherit;height:100%;transition:width .25s;display:block}.nx-task-meta{color:var(--nx-faint);font-variant-numeric:tabular-nums;flex-wrap:wrap;justify-content:space-between;gap:10px;font-size:10px;display:flex}.nx-meta-divider{color:var(--nx-faint);margin-inline:6px}.nx-task-controls{align-items:center;gap:5px;display:flex}.nx-task-details{grid-column:2/-1;gap:13px;padding:17px 0 0;display:grid}.nx-task-details>.nx-subtle{overflow-wrap:anywhere;font-size:11px}.nx-small-select{color:var(--nx-muted);align-items:center;gap:8px;font-size:11px;display:flex}.nx-small-select select{background:var(--nx-input);border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));min-height:30px;color:var(--nx-text);border-radius:7px;padding:4px 7px}.nx-state-error{color:var(--nx-error)!important}.nx-diagnose-start{text-align:center;padding:30px 28px 23px}.nx-diagnose-symbol{corner-shape:var(--sunday-g2-corner,superellipse(2));width:49px;height:49px;color:var(--nx-accent);background:#2a3d30;border-radius:15px;place-items:center;margin:0 auto 15px;display:grid}.nx-diagnose-start>h2{letter-spacing:-.025em;font-size:19px;font-weight:550}.nx-diagnose-start>p{color:var(--nx-muted);margin-top:7px;font-size:12px}.nx-diagnose-start>.nx-inline-form{max-width:580px;margin:22px auto 0}.nx-diagnose-options{color:var(--nx-muted);flex-wrap:wrap;justify-content:center;align-items:center;gap:20px;margin-top:17px;font-size:11px;display:flex}.nx-diagnose-options>label{cursor:pointer;align-items:center;gap:5px;display:flex}.nx-diagnose-options input{accent-color:var(--nx-accent);width:12px;height:12px;margin:0}.nx-report-heading{align-items:center;gap:14px;margin-bottom:20px;display:flex}.nx-result-icon{width:44px;height:44px;color:var(--nx-accent);corner-shape:var(--sunday-g2-corner,superellipse(2));background:#273f2f;border-radius:13px;place-items:center;display:grid}.nx-result-icon.is-failure{color:var(--nx-warning);background:#3c3324}.nx-report-heading h2{font-size:16px}.nx-report-heading p{color:var(--nx-muted);margin-top:4px;font-size:11px}.nx-check-list{gap:0;display:grid}.nx-check-row{border-bottom:1px solid var(--nx-line);grid-template-columns:20px minmax(0,1fr) auto 66px;align-items:center;gap:11px;min-height:47px;display:grid}.nx-check-row:last-child{border-bottom:0}.nx-check-status{corner-shape:round;width:18px;height:18px;color:var(--nx-accent);border:1px solid #3f5b49;border-radius:50%;place-items:center;display:grid}.nx-check-status.is-failure{color:var(--nx-error);border-color:#70504d}.nx-check-row strong{font-size:12px;font-weight:450}.nx-check-row>span:not(.nx-check-status){color:var(--nx-muted);font-size:11px}.nx-check-row time{color:var(--nx-faint);text-align:right;font-variant-numeric:tabular-nums;font-size:11px}.nx-report-advice{color:var(--nx-muted);font-size:12px;line-height:1.8;margin-top:17px!important}.nx-report-detail-button{margin-top:10px;padding-left:0;font-size:11px}.nx-check-evidence{gap:14px;margin-top:10px;display:grid}.nx-check-evidence>div{background:var(--nx-input);corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:9px;min-width:0;padding:12px}.nx-check-evidence strong{color:var(--nx-muted);font-size:11px;font-weight:500}.nx-check-evidence p{overflow-wrap:anywhere;white-space:pre-wrap;color:var(--nx-faint);margin-top:6px;font-size:11px;line-height:1.7}.nx-history>.nx-section-heading{padding-bottom:10px}.nx-history-row{border:0;border-bottom:1px solid var(--nx-line);text-align:left;width:100%;color:var(--nx-text);background:0 0;align-items:center;gap:12px;padding:13px 2px;display:flex}.nx-history-row:hover{background:color-mix(in srgb, var(--nx-text) 3%, transparent)}.nx-history-row>strong{text-overflow:ellipsis;flex:1;min-width:0;font-size:12px;font-weight:500;overflow:hidden}.nx-history-row>span:not(.nx-history-result),.nx-history-row>time{color:var(--nx-faint);font-size:10px}.nx-history-result{color:var(--nx-accent)}.nx-history-result.is-failure{color:var(--nx-warning)}.nx-diagnose-empty{padding-block:28px;font-size:12px}.nx-diagnose-pending>p{color:var(--nx-muted);margin-block:15px;font-size:12px}.nx-skeleton{background:linear-gradient(100deg, var(--nx-line) 20%, #303b33 45%, var(--nx-line) 70%);corner-shape:var(--sunday-g2-corner,superellipse(2));background-size:220% 100%;border-radius:8px;animation:1.6s infinite nx-loading-sheen}.nx-skeleton-title{width:180px;height:15px}.nx-skeleton-row{width:100%;height:35px;margin-block:10px}.nx-loading-banner{height:100px}.nx-loading-grid{grid-template-columns:1.7fr 1fr;gap:20px;margin-top:20px;display:grid}.nx-loading-chart{height:250px}.nx-loading>p{color:var(--nx-muted);margin-top:18px;font-size:12px}.nx-loading>.nx-button{margin-top:14px}.nx-interface-list{padding-block:0}.nx-interface{border-bottom:1px solid var(--nx-line);grid-template-columns:40px minmax(0,1fr);gap:16px;padding:22px 0;display:grid}.nx-interface:last-child{border:0}.nx-interface strong{font-size:13px;font-weight:500}.nx-interface dl{gap:7px;margin:10px 0 0;display:grid}.nx-interface dl>div{gap:18px;min-width:0;font-size:11px;display:flex}.nx-interface dt{min-width:52px;color:var(--nx-faint)}.nx-interface dd{color:var(--nx-muted);overflow-wrap:anywhere;margin:0}.nx-query-result{border-top:1px solid var(--nx-line);padding-top:14px}.nx-query-address{font-variant-numeric:tabular-nums;margin-top:8px;font-size:13px}.nx-rule-row{grid-template-columns:minmax(0,1fr) minmax(100px,.65fr) 30px;gap:8px;display:grid}.nx-table-panel{padding:0;overflow:hidden}.nx-table-scroll{max-width:100%;overflow:auto}.nx-table{border-collapse:collapse;white-space:nowrap;text-align:left;width:100%;font-size:12px}.nx-table th{color:var(--nx-faint);border-bottom:1px solid var(--nx-line);padding:13px 17px;font-size:10px;font-weight:450}.nx-table td{color:var(--nx-muted);border-bottom:1px solid #29312c;padding:14px 17px}.nx-table tr:last-child td{border-bottom:0}.nx-table td strong{color:var(--nx-text);text-overflow:ellipsis;max-width:180px;font-size:12px;font-weight:500;display:block;overflow:hidden}.nx-table td small{color:var(--nx-faint);margin-top:3px;font-size:10px;display:block}.nx-table tbody tr:hover{background:#202822}.nx-table .nx-data-cell{font-variant-numeric:tabular-nums;font-size:11px}.nx-protocol{color:var(--nx-faint);corner-shape:var(--sunday-g2-corner,superellipse(2));border:1px solid #39433c;border-radius:4px;padding:2px 5px;font-size:10px}.nx-connection-state{color:var(--nx-faint);font-size:11px}.nx-connection-state.is-live{color:#9bc9ac}.nx-table-loading{padding:10px 18px}.nx-load-more{border-top:1px solid var(--nx-line);border-radius:0;width:100%;min-height:39px;font-size:11px}.nx-application-actions{grid-template-columns:1fr 1fr;gap:24px;padding-block:8px;display:grid}.nx-application-actions p{color:var(--nx-muted);margin:6px 0 13px;font-size:11px}.nx-transaction-list>.nx-panel-heading{margin-bottom:5px}.nx-transaction{border-bottom:1px solid var(--nx-line);align-items:center;gap:13px;padding:16px 0;display:flex}.nx-transaction:last-child{border-bottom:0}.nx-transaction-icon{color:var(--nx-faint)}.nx-transaction>div{overflow-wrap:anywhere;flex:1;min-width:0}.nx-transaction strong{font-size:12px;font-weight:500}.nx-transaction p,.nx-transaction small{color:var(--nx-faint);margin-top:3px;font-size:10px;display:block}.nx-status-text{color:var(--nx-muted);white-space:nowrap;font-size:10px}.nx-status-text.is-warning{color:var(--nx-warning)}.nx-schedule-form{margin-top:15px}.nx-schedule-row{border-bottom:1px solid var(--nx-line);align-items:center;gap:12px;padding:15px 0;display:flex}.nx-schedule-row:last-child{border-bottom:0}.nx-schedule-row>div{flex:1;min-width:0}.nx-schedule-row strong{overflow-wrap:anywhere;font-size:12px;font-weight:500}.nx-schedule-row small{color:var(--nx-faint);margin-top:4px;font-size:10px;display:block}.nx-settings-rows{padding-block:0}.nx-settings-rows>div{border-bottom:1px solid var(--nx-line);justify-content:space-between;align-items:center;gap:24px;padding:20px 0;display:flex}.nx-settings-rows>div:last-child{border:0}.nx-settings-rows strong{font-size:12px;font-weight:500;display:block}.nx-settings-rows small{color:var(--nx-muted);margin-top:5px;font-size:11px;display:block}.nx-host .plugin-page-instance{height:100%}.nx-quick-app{--nx-text:var(--theme-backdrop-text,var(--theme-main-text,#e8eeeb));--nx-muted:color-mix(in srgb, var(--nx-text) 60%, transparent);--nx-faint:color-mix(in srgb, var(--nx-text) 40%, transparent);--nx-line:color-mix(in srgb, var(--nx-text) 11%, transparent);--nx-accent:var(--green,#8ae6bf);--nx-accent-ink:color-mix(in srgb, var(--green,#8ae6bf) 18%, #000);--nx-panel:transparent;--nx-panel-hover:color-mix(in srgb, var(--nx-text) 7%, transparent);--nx-input:color-mix(in srgb, var(--nx-text) 5%, transparent);background:0 0;border:0;border-radius:0;width:100%;max-width:100%;height:auto;min-height:0;padding:0;display:block;overflow:visible}.nx-pill-list{flex-direction:column;gap:8px;display:flex}.nx-quick-pill{border:1px solid color-mix(in srgb, var(--nx-text) 9%, transparent);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--nx-text) 4%, transparent);width:100%;min-height:46px;box-shadow:inset 0 1px 0 color-mix(in srgb, var(--nx-text) 5%, transparent);color:var(--nx-text);border-radius:999px;align-items:center;gap:8px;padding:6px 8px 6px 10px;transition:border-color .16s,background .16s;display:flex}.nx-quick-pill:focus-within{border-color:color-mix(in srgb, var(--nx-accent) 42%, var(--nx-line))}.nx-quick-pill.is-on{border-color:color-mix(in srgb, var(--nx-accent) 30%, transparent);background:color-mix(in srgb, var(--nx-accent) 6%, transparent)}.nx-pill-icon{corner-shape:round;background:color-mix(in srgb, var(--nx-text) 6%, transparent);width:30px;height:30px;color:var(--nx-muted);border-radius:50%;flex:0 0 30px;place-items:center;display:grid}.nx-quick-pill.is-on .nx-pill-icon{background:color-mix(in srgb, var(--nx-accent) 13%, transparent);color:var(--nx-accent)}.nx-pill-value{min-width:0;color:var(--nx-muted);font-variant-numeric:tabular-nums;letter-spacing:-.01em;flex:1;font-size:11px}.nx-pill-value.is-live{color:var(--nx-accent)}.nx-mini-action{border:1px solid var(--nx-line);corner-shape:round;width:32px;height:32px;color:var(--nx-muted);background:0 0;border-radius:50%;flex:0 0 32px;place-items:center;padding:0;transition:border-color .16s,background .16s,color .16s;display:grid}.nx-mini-action:hover:not(:disabled){border-color:color-mix(in srgb, var(--nx-accent) 36%, var(--nx-line));color:var(--nx-text)}.nx-mini-action.is-on,.nx-mini-action.is-ready{background:var(--nx-accent);color:var(--nx-accent-ink);border-color:#0000}.nx-mini-action:disabled{opacity:.38}.nx-node-wrap{flex:1;align-items:center;min-width:0;display:flex;position:relative}.nx-quick-app .nx-node-wrap .ui-select{width:100%}.nx-quick-app .nx-node-wrap .ui-select-trigger{min-height:32px;color:var(--nx-text);background:0 0;border:0;padding-left:2px;font-size:11px}.nx-download-form{flex:1;align-items:center;gap:6px;min-width:0;display:flex}.nx-download-form>input{min-width:0;height:32px;color:var(--nx-text);background:0 0;border:0;outline:none;flex:1;padding:0 2px;font-size:11px}.nx-download-form>input::placeholder{color:var(--nx-faint)}.nx-quick-error,.nx-quick-note{overflow-wrap:anywhere;font-size:10px;line-height:1.5;margin:8px 4px 0!important}.nx-quick-error{color:var(--nx-error)}.nx-quick-note{color:var(--nx-accent)}@keyframes nx-loading-sheen{to{background-position:-220% 0}}@container nx-shell (width<=850px){.nx-sidebar{flex-basis:76px;width:76px;padding-inline:9px}.nx-header{padding:23px 22px 20px}.nx-content{padding:0 22px 24px}.nx-notice{margin-inline:22px}.nx-panel{padding:17px}.nx-dashboard-grid{grid-template-columns:minmax(0,1.65fr) minmax(205px,1fr);gap:16px}.nx-dashboard-hero{grid-template-columns:minmax(0,1.5fr) minmax(210px,1fr)}.nx-dashboard-tiles{grid-template-columns:repeat(2,minmax(0,1fr))}.nx-dashboard-lower{grid-template-columns:minmax(0,1fr)}.nx-stat-bar{grid-template-columns:repeat(2,minmax(0,1fr))}.nx-stat:nth-child(3){border-top:1px solid var(--nx-line);border-left:0}.nx-stat:nth-child(4){border-top:1px solid var(--nx-line)}.nx-home-grid{grid-template-columns:minmax(0,1fr)}.nx-quick-card{min-height:0}.nx-proxy-top{grid-template-columns:minmax(0,1fr)}.nx-accel-control{grid-template-columns:auto minmax(0,1fr)}.nx-accel-control>.nx-button{grid-column:1/-1;width:100%}.nx-accel-grid,.nx-accel-lower{grid-template-columns:minmax(0,1fr)}.nx-dashboard-main,.nx-dashboard-side{gap:16px}.nx-acceleration{gap:13px;padding:19px 20px}.nx-acceleration-copy h2{font-size:16px}.nx-acceleration-icon{corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:13px;flex-basis:44px;width:44px;height:44px}.nx-speed-values{gap:19px}.nx-speed-values strong{font-size:17px}.nx-speed-values small{display:none}.nx-two-columns{grid-template-columns:minmax(0,1.4fr) minmax(205px,1fr);gap:16px}.nx-task-list{padding-block:0}.nx-task-meta{font-size:10px}.nx-total strong{font-size:13px}}@container nx-shell (width<=680px){.nx-dashboard-grid,.nx-two-columns{grid-template-columns:minmax(0,1fr)}.nx-line-meter{display:none}.nx-download-stats{grid-template-columns:minmax(0,1fr)}.nx-download-stats>div+div{border-top:1px solid var(--nx-line);border-left:0}.nx-dashboard-side{grid-template-columns:1fr 1fr;display:grid}.nx-dashboard-side>.nx-modes{grid-column:1/-1}.nx-dashboard-side .nx-mode-options{grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;display:grid}.nx-dashboard-side .nx-mode{align-items:flex-start;gap:7px;padding:10px 8px}.nx-dashboard-side .nx-mode>svg{display:none}.nx-dashboard-side .nx-mode-dot{width:12px;height:12px;margin-top:2px}.nx-mode small{font-size:10px}.nx-acceleration-copy p{font-size:11px}.nx-acceleration>.nx-button{padding-inline:12px;font-size:11px}.nx-section-heading{gap:10px}.nx-section-heading p{font-size:11px}.nx-form-grid{grid-template-columns:1fr}.nx-application-actions{grid-template-columns:1fr;gap:22px}.nx-plot{height:160px}.nx-node-list--compact{max-height:190px}}@container nx-shell (width<=520px){.nx-sidebar{flex-basis:59px;width:59px;padding:18px 6px 12px}.nx-brand{padding-bottom:18px}.nx-brand span{display:none}.nx-nav-item{corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:9px;gap:4px;min-height:47px}.nx-nav-item span{font-size:10px}.nx-nav-item svg{width:18px;height:18px}.nx-nav-divider{margin-block:11px}.nx-sidebar-foot>span:last-child{display:none}.nx-header{padding:20px 16px 18px}.nx-header h1{font-size:23px}.nx-header p{font-size:11px}.nx-content{padding:0 16px 22px}.nx-notice{margin:0 16px 14px}.nx-header-actions{gap:5px}.nx-live-label{font-size:10px}.nx-live-label>.nx-live-dot{display:none}.nx-acceleration{flex-wrap:wrap;gap:12px;padding:17px}.nx-acceleration-copy{min-width:130px}.nx-acceleration-copy h2{gap:7px}.nx-acceleration>.nx-button{min-height:34px;margin-left:56px}.nx-acceleration-icon{flex-basis:42px;width:42px;height:42px}.nx-panel{padding:16px}.nx-dashboard,.nx-view-stack{gap:16px}.nx-dashboard-side{grid-template-columns:minmax(0,1fr)}.nx-dashboard-side>.nx-modes{grid-column:auto}.nx-dashboard-side .nx-mode-options{display:flex}.nx-dashboard-side .nx-mode>svg{display:block}.nx-dashboard-side .nx-mode{align-items:center}.nx-plot{height:140px}.nx-speed-values{gap:23px}.nx-speed-values strong{font-size:16px}.nx-inline-form{gap:8px}.nx-inline-form>.nx-button{padding-inline:10px;font-size:11px}.nx-inline-form .nx-fit-select{min-width:82px;font-size:11px}.nx-site-shortcuts{gap:1px}.nx-site-shortcuts>span{width:100%;margin-bottom:3px}.nx-download-row{grid-template-columns:28px minmax(0,1fr) auto;gap:10px;padding-block:19px}.nx-file-icon{corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:8px;width:28px;height:35px}.nx-file-icon>svg{width:17px}.nx-task-title{flex-direction:column;align-items:flex-start;gap:3px}.nx-task-title>strong{max-width:100%;font-size:12px}.nx-task-title>span{font-size:9px}.nx-task-controls{gap:1px}.nx-task-controls>.nx-icon-button{min-width:27px;padding:4px}.nx-task-meta{gap:4px;font-size:9px}.nx-task-meta>span{width:100%}.nx-task-details{grid-column:1/-1;padding-top:14px}.nx-filter-tabs>button{padding-inline:8px;font-size:11px}.nx-task-list{padding-block:0}.nx-diagnose-start{padding:24px 16px 18px}.nx-diagnose-start>h2{font-size:17px}.nx-diagnose-start>.nx-inline-form{margin-top:18px}.nx-diagnose-options{gap:12px;font-size:10px}.nx-check-row{grid-template-columns:18px minmax(0,1fr) auto 47px;gap:8px}.nx-check-row strong{font-size:11px}.nx-check-row time{font-size:10px}.nx-history-row{gap:9px}.nx-history-row>span:not(.nx-history-result){display:none}.nx-history-row>time{font-size:9px}.nx-section-heading>div{min-width:0}.nx-section-heading h2{font-size:13px}.nx-section-heading>.nx-button{padding-inline:9px;font-size:11px}.nx-schedule-form{flex-wrap:wrap}.nx-schedule-form>.nx-input:first-child{flex-basis:100%}.nx-schedule-row{gap:8px}.nx-schedule-row>.nx-button:not(.nx-icon-button){padding-inline:5px;font-size:10px}.nx-schedule-row strong{font-size:11px}.nx-settings-rows>div{gap:12px}.nx-settings-rows small{font-size:10px}.nx-event{gap:8px;font-size:11px}.nx-event>time{font-size:9px}.nx-rule-row{grid-template-columns:minmax(0,1fr) 96px 24px;gap:5px}.nx-rule-row .nx-input{padding-inline:8px;font-size:11px}.nx-loading-grid{grid-template-columns:1fr}.nx-loading-grid>.nx-skeleton:last-child{display:none}}@media (prefers-reduced-motion:reduce){.nx-app *{scroll-behavior:auto!important;transition:none!important;animation:none!important}}.nx-status-strip{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-panel);border-radius:16px;grid-template-columns:repeat(3,minmax(0,1fr)) auto;align-items:center;gap:16px;padding:16px 20px;display:grid}.nx-status-cell{flex-direction:column;gap:3px;min-width:0;display:flex}.nx-status-cell>span{color:var(--nx-muted);font-size:11px}.nx-status-cell>strong{text-overflow:ellipsis;white-space:nowrap;font-size:14px;font-weight:600;overflow:hidden}.nx-status-cell>em{color:var(--nx-faint);text-overflow:ellipsis;white-space:nowrap;font-size:11px;font-style:normal;overflow:hidden}.nx-status-cell>em.is-ok{color:var(--nx-accent)}.nx-status-cell>em.is-warn{color:var(--nx-warning)}.nx-status-action{white-space:nowrap}.nx-home-link{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--nx-panel);width:100%;color:inherit;text-align:left;border-radius:16px;align-items:center;gap:12px;padding:14px 18px;display:flex}.nx-home-link:hover{border-color:color-mix(in srgb, var(--nx-accent) 30%, var(--nx-line))}.nx-home-link-copy{flex-direction:column;flex:1;gap:2px;min-width:0;display:flex}.nx-home-link-copy>strong{font-size:13px}.nx-home-link-copy>em{color:var(--nx-muted);font-size:11px;font-style:normal}.nx-settings{grid-template-columns:168px minmax(0,1fr);align-items:start;gap:18px;display:grid}.nx-settings-tabs{flex-direction:column;gap:4px;display:flex;position:sticky;top:0}.nx-settings-tab{corner-shape:var(--sunday-g2-corner,superellipse(2));color:var(--nx-muted);text-align:left;background:0 0;border:1px solid #0000;border-radius:10px;align-items:center;gap:8px;padding:9px 11px;font-size:12px;display:flex}.nx-settings-tab:hover{background:color-mix(in srgb, var(--nx-text) 6%, transparent);color:var(--nx-text)}.nx-settings-tab.is-active{border-color:color-mix(in srgb, var(--nx-accent) 26%, transparent);background:color-mix(in srgb, var(--nx-accent) 11%, transparent);color:var(--nx-accent)}.nx-settings-body{min-width:0}@media (width<=860px){.nx-settings{grid-template-columns:1fr}.nx-settings-tabs{flex-flow:wrap;position:static}}.nx-interconnect-hero{align-items:center;gap:14px;display:flex}.nx-interconnect-hero .nx-control-copy{flex:1;min-width:0}.nx-interconnect-hero h2{font-size:15px}.nx-interconnect-hero p{color:var(--nx-muted);margin-top:3px;font-size:12px}.nx-interconnect-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;display:grid}@media (width<=860px){.nx-interconnect-grid{grid-template-columns:1fr}}.nx-fact-list{flex-direction:column;gap:6px;margin:10px 0;display:flex}.nx-fact{justify-content:space-between;gap:12px;font-size:12px;display:flex}.nx-fact>span{color:var(--nx-muted)}.nx-network-result{border-top:1px solid var(--nx-line);flex-direction:column;gap:8px;margin-top:14px;padding-top:14px;display:flex}.nx-network-result>strong{font-size:14px}.nx-download-settings{padding:0}.nx-settings-toggle{width:100%;color:inherit;text-align:left;background:0 0;border:0;align-items:center;gap:10px;padding:13px 18px;display:flex}.nx-settings-toggle>span:first-of-type{font-size:13px;font-weight:600}.nx-settings-toggle>.nx-subtle{flex:1}.nx-download-settings .nx-form-grid{padding:0 18px 18px}.nx-subscribe-actions{flex-wrap:wrap;gap:8px;display:flex}.nx-subscribe-list{flex-direction:column;gap:8px;display:flex}.nx-subscribe-row{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:10px;align-items:center;gap:10px;padding:8px 10px;display:flex}.nx-subscribe-host{text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0;font-size:13px;overflow:hidden}.nx-form-field--wide{grid-column:span 2}.nx-form-field--wide>small{font-size:11px}.nx-mount:not(.nx-mount--quick){container:easy/inline-size}.nx2 .en-path{border-block:1px solid var(--nx-line);grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;padding:18px 0;display:grid}.nx2 .en-path>div{border-inline-start:2px solid var(--nx-line);gap:6px;padding-inline:16px;display:grid}.nx2 .en-path>div:first-child{border-color:var(--nx-accent)}.nx2 .en-path span{color:var(--nx-muted);font-size:12px}.nx2 .en-path strong{font-size:16px;font-weight:600}.nx2 button.en-link{color:var(--nx-text);cursor:pointer;background:0 0;border:none;flex:1;align-items:center;gap:6px;padding:5px 0;font-weight:600;display:inline-flex}.nx2 button.en-link:hover{text-decoration:underline}.nx2 :is(button,input,select,textarea,a):focus-visible,.nx2 .sunday-switch:focus-within{outline:2px solid var(--nx-text);outline-offset:2px}.nx2 .nx2-rail-item.is-active{background:var(--nx-panel);color:var(--nx-text);box-shadow:inset 3px 0 var(--nx-accent)}.nx2 .nx2-station-top{flex-wrap:wrap}.nx2 .nx2-station-title{overflow-wrap:anywhere;min-width:0}.nx2 .nx2-page,.nx2 .nx2-station{min-width:0}@container easy (width<=900px){.nx-app.nx2:not(.nx2--direct){grid-template:auto minmax(0,1fr)/minmax(0,1fr)}.nx2 .nx2-rail{flex-direction:row;align-items:center;gap:3px;padding:6px;display:flex}.nx2 .nx2-brand{display:none}.nx2 .nx2-rail nav{flex:1;grid-template-columns:repeat(6,minmax(0,1fr));display:grid}.nx2 .nx2-rail-item{flex-direction:column;justify-content:center;align-items:center;gap:3px;min-width:0;margin:0;padding:7px 2px;font-size:11px;display:flex}.nx2 .nx2-rail-settings{width:14%}.nx2 .nx2-rail-item.is-active{box-shadow:inset 0 -2px var(--nx-accent)}.nx2 .nx2-settings{grid-template-columns:1fr;gap:12px}.nx2 .nx2-settings-tabs{flex-flow:wrap;display:flex;position:static}}@container easy (width<=620px){.nx2 .nx2-stations{grid-template-columns:1fr}.nx2 .nx2-body{padding:12px}.nx2 .en-path{gap:4px;padding:12px 0}.nx2 .en-path>div{padding-inline:6px}.nx2 .en-path strong{font-size:13px}.nx2 .nx2-row{overflow-wrap:anywhere;flex-wrap:wrap}}@media (prefers-reduced-motion:reduce){.nx2 *,.nx2 :after,.nx2 :before{transition:none!important;animation:none!important}}.nx2:not([data-easynet-page=transfer]):not(:has([data-page=transfer].is-active)) .nx2-top h1{clip-path:none;width:auto;height:auto;font-size:var(--type-3xl,22px);font-weight:650;position:static;overflow:visible}.nx2 .nx2-row-hint,.nx2 .nx2-station-state{color:color-mix(in srgb,var(--nx-text) 78%,var(--nx-bg))}.nx2 .nx2-rail-item:focus-visible{outline-offset:-2px}.nx2 .nx2-rail-item{min-height:42px}.nx-app.nx2{--nx-muted:color-mix(in srgb,var(--nx-text) 76%,var(--nx-bg));--nx-faint:color-mix(in srgb,var(--nx-text) 69%,var(--nx-bg));--nx-rail:color-mix(in srgb,var(--nx-text) 4%,var(--nx-bg));--nx-panel:color-mix(in srgb,var(--nx-text) 5%,var(--nx-bg));--nx-input:color-mix(in srgb,var(--nx-text) 9%,var(--nx-bg))}.nx2 .nx2-brand{color:var(--nx-text);font-size:15px}.nx2 .nx2-rail-item{transition:none}.nx2 .nx2-empty-line{color:var(--nx-muted)}.nx2 .nx2-body{scrollbar-gutter:stable}.nx2 .nx2-rail-item.is-active{background:color-mix(in srgb,var(--nx-text) 9%,var(--nx-bg))}.nx2 .nx2-station-top .nx2-station-title{flex-wrap:wrap;align-items:baseline;gap:4px;display:flex}.nx-app.nx2{--settings-main-text:var(--nx-text);--settings-control-solid:var(--nx-accent);--settings-control-text:var(--nx-accent-ink);--space-1:5px;--alpha-hover:8%;--alpha-active:12%;font-family:var(--font-sans,Inter, \"Segoe UI\", \"Microsoft YaHei\", sans-serif)}.nx2 .en-heading{flex:260px;min-width:0}.nx2 .en-heading p{color:var(--nx-muted);font-size:var(--type-sm,12px);margin:5px 0 0;line-height:1.5}.nx2 .nx2-top .en-heading h1{letter-spacing:-.03em;margin:0;line-height:1.25}.nx2 .en-action{border-radius:var(--radius-sm,6px);corner-shape:var(--sunday-g2-corner,superellipse(2));gap:5px;min-height:32px;padding:6px 11px;font-size:13px}.nx2 .en-action--large{min-height:38px;padding-inline:15px}.nx2 .nx2-station:not([data-home-block]){border:0;border-bottom:1px solid var(--nx-line);background:0 0;border-radius:0;padding:0 0 18px}.nx2 .nx2-station-title .nx2-row-hint{flex-basis:100%;display:block}.nx2 .nx2-station-state{font-size:12px;line-height:1.55}.nx2 .nx2-station-icon{border-radius:var(--radius-sm,6px);corner-shape:var(--sunday-g2-corner,superellipse(2))}.nx2 .nx2-station:has(.nx-import) .nx-import{background:var(--nx-panel);corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:10px;padding:14px}.nx2 .nx2-top .nx2-top-live{margin-inline-start:auto}.nx2 :is(button,input,textarea):focus-visible{outline:2px solid var(--nx-accent);outline-offset:2px}@container easy (width<=620px){.nx2 .nx2-top .en-heading{flex-basis:100%}.nx2 .nx2-top .nx2-top-live{width:100%;margin:0}.nx2 .nx2-top .nx2-top-live button{margin-inline-start:auto}}.nx-sub-job{border:1px solid var(--nx-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--theme-main-subtle-background,var(--nx-surface));color:var(--nx-text);border-radius:12px;gap:6px;margin-block:12px;padding:10px 12px;font-size:14px;display:grid}.nx-sub-job__head,.nx-sub-job__actions{flex-wrap:wrap;align-items:center;gap:6px 10px;display:flex}.nx-sub-job__head{justify-content:space-between}.nx-sub-job__head strong{min-inline-size:0}.nx-sub-job__bytes{font-variant-numeric:tabular-nums;gap:3px;font-size:12px;display:grid}.nx-sub-progress{block-size:6px;inline-size:100%;accent-color:var(--theme-control-solid);display:block}.nx-sub-job__detail{overflow-wrap:anywhere;color:var(--nx-muted);margin:0;font-size:12px}.nx-sub-job__detail[role=alert]{color:var(--theme-main-danger,var(--nx-text))}.px-subscriptions .nx-inline-form{flex-wrap:wrap}.px-subscriptions .nx-input-with-action{min-inline-size:min(100%,160px)}", uv = ".proxy-workspace{--px-bg:#fbf7f6;--px-card:#fcf8f7;--px-ink:#141518;--px-muted:#56555f;--px-line:#d9d2d5;--px-soft-line:#e3dde0;--px-purple:#4931d2;--px-accent-line:#8061f4;--px-lavender:#eee7fc;--px-green:#157c32;--nx-bg:var(--px-bg);--nx-surface:var(--px-card);--nx-text:var(--px-ink);--nx-muted:var(--px-muted);--nx-faint:var(--px-muted);--nx-line:var(--px-line);--theme-main-text:var(--px-ink);--theme-main-background:var(--px-bg);--theme-main-border:var(--px-line);--theme-main-soft-background:#f0eaf8;--theme-main-subtle-background:#f5f0f1;--theme-main-sunken-background:#f2edee;--theme-control-text:var(--px-ink);--theme-control-background:#f8f3f3;--theme-control-solid:var(--px-purple);--theme-control-soft-background:var(--px-lavender);--theme-composer-background:snow;--theme-composer-text:var(--px-ink);block-size:100%;min-block-size:0;color:var(--px-ink);background:var(--px-bg);--lightningcss-light:initial;--lightningcss-dark: ;color-scheme:light;grid-template:minmax(0,1fr)/minmax(0,1fr);font:400 16px/1.4 system-ui,Microsoft YaHei UI,PingFang SC,sans-serif;display:grid}.proxy-workspace *,.proxy-workspace :before,.proxy-workspace :after{box-sizing:border-box}.proxy-workspace :is(h1,h2,p,dd,dl){margin:0}.proxy-workspace button{color:inherit;font:inherit;cursor:pointer}.proxy-workspace button:disabled{opacity:.55;cursor:default}.proxy-workspace :where(button,input,[role=combobox]):focus-visible{outline:2px solid var(--px-purple);outline-offset:3px}.px-main{overscroll-behavior:contain;min-block-size:0;min-inline-size:0;padding:42px 23px 55px 31px;overflow:auto}.px-header{justify-content:space-between;align-items:flex-start;gap:16px;margin-block-end:29px;padding:0 4px 0 19px;display:flex}.px-header h1{letter-spacing:-.035em;font-size:clamp(38px,3.65vw,56px);font-weight:750;line-height:1.14}.px-header p{color:var(--px-muted);margin-block-start:4px;font-size:23px}.px-power{corner-shape:var(--sunday-g2-corner,superellipse(2));white-space:nowrap;background:#efeaec;border:1px solid #d4cdd2;border-radius:100px;justify-content:center;align-self:flex-start;align-items:center;gap:17px;min-block-size:67px;min-inline-size:201px;margin-block-start:14px;padding:7px 22px;display:inline-flex;font-size:25px!important}.px-power:not(:disabled):hover{filter:brightness(.965)}.px-power.is-connected{color:#fff;background:#1e9039;border-color:#137f2f}.px-message{color:#383543;border-inline-start:1px solid var(--px-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:#f1eaf7;border-radius:8px;justify-content:space-between;align-items:center;gap:14px;padding:10px 17px;display:flex;margin-block-end:14px!important}.px-message[role=alert]{color:#8c2832;background:#f9e9ec}.px-card{border:1px solid var(--px-line);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--px-card);border-radius:18px;min-inline-size:0}.px-path{padding:26px 30px 23px 34px}.px-flow{grid-template-columns:1fr minmax(38px,.59fr) 1.27fr minmax(38px,.6fr) 1fr;align-items:center;gap:3px;display:grid}.px-node{border:1px solid var(--px-line);corner-shape:var(--sunday-g2-corner,superellipse(2));min-block-size:89px;min-inline-size:0;color:var(--px-ink);background:#f8f3f3;border-radius:23px;justify-content:center;align-items:center;gap:22px;padding:8px 16px;display:flex}.px-node>div{min-inline-size:0}.px-node svg,.px-node img{flex:none}.px-node strong,.px-node small{text-overflow:ellipsis;white-space:nowrap;min-inline-size:0;display:block;overflow:hidden}.px-node strong{letter-spacing:-.02em;font-size:25px;font-weight:700}.px-node small{color:var(--px-muted);font-variant-numeric:tabular-nums;margin-block-start:3px;font-size:18px}.px-node--out{gap:21px;min-block-size:92px}.px-node--out.is-active{border-color:var(--px-accent-line);background:#eee7fc}.px-path-flag{object-fit:cover;corner-shape:var(--sunday-g2-corner,superellipse(2));border:1px solid #dcd5e3;border-radius:5px;block-size:39px;inline-size:54px}.px-dotted{color:#bdabd0;justify-content:center;align-items:center;gap:min(8%,11px);display:flex}.px-dotted i{background:currentColor;border-radius:50%;flex:none;block-size:6px;inline-size:6px}.px-dotted svg{flex:none;margin-inline-start:-4px}.px-dotted i:first-child{opacity:.28}.px-dotted i:nth-child(2){opacity:.43}.px-dotted i:nth-child(3){opacity:.58}.px-dotted i:nth-child(4){opacity:.72}.px-dotted i:nth-child(5){opacity:.85}.px-flow[data-route-kind=node] .px-dotted{color:#815cff}.px-path-footer{justify-content:space-between;align-items:flex-end;gap:29px;min-block-size:60px;margin-block-start:23px;display:flex}.px-wave{flex:1;align-self:stretch;align-items:flex-end;min-inline-size:0;display:flex}.px-wave svg[data-proxy-wave]{block-size:49px;inline-size:100%;overflow:visible}.px-wave-empty{color:var(--px-muted);align-items:center;gap:10px;padding:12px 0;font-size:15px;display:inline-flex}.px-wave-empty svg{color:var(--px-purple);opacity:.65}.px-rates{white-space:nowrap;align-self:center;align-items:center;gap:26px;display:flex}.px-rates>span{align-items:center;gap:6px;display:flex}.px-rates>span+span{border-inline-start:1px solid var(--px-line);padding-inline-start:26px}.px-rates svg{color:var(--px-purple)}.px-rates b{font-variant-numeric:tabular-nums;font-size:20px;font-weight:680}.proxy-workspace .px-green{color:var(--px-green)}.px-lower{grid-template-columns:minmax(0,1.545fr) minmax(0,1fr);gap:21px;margin-block-start:28px;display:grid}.px-lower h2{letter-spacing:-.025em;font-size:26px;font-weight:720}.px-node-list{min-block-size:406px;padding:20px 15px 14px}.px-nodes-heading{border-block-end:1px solid var(--px-soft-line);justify-content:space-between;align-items:center;gap:9px;min-block-size:58px;margin:0 8px;padding:0 2px 19px;display:flex}.px-filters{flex-wrap:wrap;justify-content:flex-end;gap:4px;display:flex}.px-filters button{corner-shape:var(--sunday-g2-corner,superellipse(2));text-align:center;white-space:nowrap;color:var(--px-muted);background:0 0;border:0;border-radius:13px;padding:6px 18px;font-size:18px}.px-filters button[aria-pressed=true],.px-filters button:hover{color:#2c16ba;background:#ece4fa}.px-node-controls{border-block-end:1px solid var(--px-soft-line);flex-wrap:wrap;align-items:center;gap:8px;margin:0 10px;padding:10px 1px;display:flex}.px-node-controls input{border:1px solid var(--px-line);corner-shape:var(--sunday-g2-corner,superellipse(2));min-block-size:34px;min-inline-size:0;color:var(--px-ink);font:inherit;background:snow;border-radius:8px;flex:135px;padding:4px 9px}.px-node-head,.px-choice{grid-template-columns:minmax(0,1fr) 89px 69px 35px;align-items:center;gap:10px;display:grid}.px-node-head{min-block-size:59px;color:var(--px-muted);padding:3px 12px 4px 51px;font-size:17px}.px-node-column{align-items:center;gap:12px;min-inline-size:0;display:flex}.px-node-column>span{flex:none}.px-group-inline{min-inline-size:0;max-inline-size:min(80%,160px)}.px-node-head>span:nth-child(2),.px-node-head>span:nth-child(3){text-align:center}.px-node-rows{display:grid}.px-choice-row{min-inline-size:0;position:relative}.px-choice-row:not(:last-child):after{content:\"\";border-block-end:1px solid var(--px-soft-line);pointer-events:none;position:absolute;inset-block-end:0;inset-inline:12px}.px-choice-row.is-selected:after{content:none}.px-choice{corner-shape:var(--sunday-g2-corner,superellipse(2));text-align:start;background:0 0;border:0;border-radius:10px;min-block-size:63px;inline-size:100%;padding:6px 12px}.px-choice:hover{background:#f4edf8}.px-choice-row.is-selected .px-choice{background:var(--px-lavender);min-block-size:59px;margin-block:1px 3px}.px-choice-label{align-items:center;gap:15px;min-inline-size:0;display:flex}.px-radio{background:snow;border:1.5px solid #bdb7bf;border-radius:50%;flex:0 0 22px;place-items:center;block-size:22px;display:grid}.px-choice[aria-pressed=true] .px-radio{border-color:#4c33d4}.px-choice[aria-pressed=true] .px-radio:after{content:\"\";background:#4c33d4;border-radius:50%;block-size:10px;inline-size:10px}.px-flag{corner-shape:var(--sunday-g2-corner,superellipse(2));object-fit:cover;border:1px solid #dfd8dc;border-radius:3px;flex:0 0 37px;block-size:26px;inline-size:37px}.px-flag--unknown{color:#7a707d;background:#f3edef;place-items:center;display:grid}.px-node-title{min-inline-size:0;overflow:hidden}.px-node-title strong,.px-node-title small{text-overflow:ellipsis;white-space:nowrap;display:block;overflow:hidden}.px-node-title strong{font-size:20px;font-weight:650}.px-node-title small{color:var(--px-muted);font-size:13px}.px-delay{text-align:center;font-variant-numeric:tabular-nums;font-size:19px}.px-signal{justify-content:center;align-self:center;align-items:flex-end;gap:3px;min-block-size:23px;display:flex}.px-signal i{background:#ccc4cc;border-radius:2px;block-size:7px;inline-size:4px}.px-signal i:nth-child(2){block-size:11px}.px-signal i:nth-child(3){block-size:16px}.px-signal i:nth-child(4){block-size:22px}.px-signal i.is-filled{background:#169b3e}.px-check{color:var(--px-purple);place-items:center;display:grid}.px-icon-action{corner-shape:var(--sunday-g2-corner,superellipse(2));min-block-size:28px;min-inline-size:28px;color:var(--px-muted);background:0 0;border:0;border-radius:7px;place-items:center;display:inline-grid}.px-icon-action:hover{background:#e9def4}.px-test-delay{color:#645864;opacity:0;position:absolute;inset-block-start:50%;inset-inline-end:16px;transform:translateY(-50%)}@media (hover:none){.px-test-delay:not(.px-test-delay--selected){opacity:1}}.px-choice-row:hover .px-test-delay,.px-test-delay:focus-visible{opacity:1}:is(.px-choice-row:hover .px-check,.px-choice-row:focus-within .px-check:has(svg)){opacity:0}.px-empty{color:var(--px-muted);padding:23px 14px;font-size:16px}.px-side{align-content:start;gap:20px;min-inline-size:0;display:grid}.px-mode,.px-subscriptions{padding:20px 20px 24px}.px-mode{min-block-size:210px}.px-mode p{color:var(--px-muted);margin:14px 6px 0;font-size:18px}.px-modes{grid-template-columns:repeat(3,minmax(0,1fr));gap:4px;margin-block-start:27px;display:grid}.px-modes button{border:1px solid var(--px-line);corner-shape:var(--sunday-g2-corner,superellipse(2));white-space:nowrap;background:#fbf7f6;border-radius:11px;justify-content:center;align-items:center;gap:9px;min-block-size:56px;min-inline-size:0;padding:4px 8px;font-size:19px;display:flex}.px-modes button svg{color:var(--px-muted);flex:none}.px-modes button[aria-pressed=true]{color:#2914ba;background:#f1eafc;border-color:#6544e6}.px-modes button[aria-pressed=true] svg{color:var(--px-purple)}.px-modes button:not(:disabled):hover{background:#f1eafc}.px-subscriptions{min-block-size:175px}.px-subscriptions header{border-block-end:1px solid var(--px-soft-line);align-items:center;gap:9px;padding-block-end:18px;display:flex}.px-subscription-current{justify-content:space-between;align-items:center;gap:10px;margin-block-start:18px;display:flex}.px-subscription-current>div:first-child{min-inline-size:0}.px-subscription-label{align-items:baseline;gap:9px;display:flex}.px-subscription-label strong{flex:none}.px-subscription-current .px-subscription-label small{text-overflow:ellipsis;white-space:nowrap;font-size:13px;overflow:hidden}.px-subscription-current strong{font-size:20px;display:block}.px-subscription-current small{color:var(--px-muted);overflow-wrap:anywhere;font-size:17px;display:block}.px-sub-actions{flex:none;align-items:center;gap:4px;display:flex}.px-outline,.px-text{corner-shape:var(--sunday-g2-corner,superellipse(2));white-space:nowrap;background:0 0;border-radius:9px;justify-content:center;align-items:center;gap:7px;display:inline-flex}.px-outline{border:1px solid var(--px-accent-line);background:#f4edfc;min-block-size:47px;padding:7px 17px;color:#3820c0!important;font-size:18px!important}.px-outline:not(:disabled):hover{background:#eae0f6}.px-text{border:0;min-block-size:30px;padding:3px 7px;color:var(--px-purple)!important;font-size:14px!important}.px-text:not(:disabled):hover{background:#eee5fa}.px-sub-list{margin-block:13px 0;padding:0;list-style:none}.px-sub-list li{border-block-start:1px solid var(--px-soft-line);align-items:center;gap:5px;padding:6px 0;display:flex}.px-sub-list li small{color:var(--px-muted);font-size:12px}.px-sub-list li b{overflow-wrap:anywhere;flex:1;min-inline-size:0;font-weight:550}.px-subscriptions>.nx-panel{margin-block-start:13px}@media (width<=1320px){.px-node{gap:12px}.px-node strong{font-size:22px}.px-node small{font-size:15px}.px-path{padding-inline:24px}.px-mode,.px-subscriptions{padding-inline:14px}.px-modes button{gap:6px;font-size:17px}.px-modes button svg{inline-size:21px}.px-choice-label{gap:9px}.px-node-title strong{font-size:18px}.px-node-head,.px-choice{grid-template-columns:minmax(0,1fr) 70px 50px 28px;gap:7px}.px-test-delay{inset-inline-end:12px}}@media (width<=1060px){.px-main{padding:28px 19px 36px}.px-header{padding-inline-start:4px}.px-header p{font-size:19px}.px-power{gap:10px;min-block-size:52px;min-inline-size:148px;font-size:19px!important}.px-power svg{inline-size:25px}.px-node{gap:8px;min-block-size:72px}.px-node strong{font-size:17px}.px-node small{font-size:13px}.px-node svg{inline-size:29px}.px-path-flag{block-size:26px;inline-size:35px}.px-path-footer{gap:15px}.px-rates{gap:13px}.px-rates>span+span{padding-inline-start:13px}.px-rates b{font-size:16px}.px-lower{grid-template-columns:minmax(0,1.4fr) minmax(0,1fr);gap:13px;margin-block-start:21px}.px-lower h2{font-size:21px}.px-filters button{padding-inline:9px;font-size:15px}.px-mode p,.px-subscription-current small{font-size:15px}}@media (width<=820px){.px-main{padding-inline:14px}.px-path{padding:15px 15px 14px}.px-node{corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:15px;padding-inline:6px}.px-node>svg{inline-size:22px}.px-dotted{gap:3px}.px-dotted i{block-size:3px;inline-size:3px}.px-dotted svg{inline-size:14px;margin-inline-start:0}.px-lower{grid-template-columns:minmax(0,1fr)}.px-side{grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:10px}.px-mode,.px-subscriptions{min-block-size:176px}.px-node-list{min-block-size:0}}@media (width<=560px){.px-main{padding:15px 12px 24px}.px-header{margin-block-end:17px}.px-header h1{font-size:31px}.px-header p{font-size:15px}.px-power{min-block-size:42px;min-inline-size:108px;margin-block-start:3px;padding-inline:12px;font-size:15px!important}.px-power svg{inline-size:20px}.px-flow{grid-template-columns:1fr 17px 1.14fr 17px .94fr;gap:2px}.px-node{text-align:center;align-content:center;justify-items:center;gap:4px;min-block-size:79px;padding-inline:4px;display:grid}.px-node strong{max-inline-size:100%;font-size:12px}.px-node small{font-size:10px}.px-node>div{max-inline-size:100%}.px-node>svg{block-size:19px}.px-node .px-path-flag{block-size:16px;inline-size:22px}.px-dotted i:nth-child(-n+5){display:none}.px-path-footer{flex-wrap:wrap;min-block-size:0;margin-block-start:9px}.px-wave{flex-basis:100%}.px-wave-empty{padding-block:4px;font-size:13px}.px-rates{flex-wrap:wrap;justify-content:flex-end;inline-size:100%}.px-lower,.px-side{grid-template-columns:minmax(0,1fr)}.px-node-list{padding-inline:6px}.px-sub-list li small{display:none}.px-node-head,.px-choice{grid-template-columns:minmax(0,1fr) 59px 38px 23px;gap:5px}.px-node-head{padding-inline-start:23px}.px-node-column{gap:5px}.px-node-title strong,.px-delay{font-size:15px}.px-flag{flex-basis:24px;block-size:18px;inline-size:24px}.px-radio{flex-basis:16px;block-size:16px}.px-choice[aria-pressed=true] .px-radio:after{block-size:7px;inline-size:7px}.px-choice,.px-choice-row.is-selected .px-choice{min-block-size:49px}.px-test-delay{inset-inline-end:7px}}@media (width<=820px){.px-side{grid-row:1}.px-subscriptions{grid-area:1/1}}@media (width<=560px){.px-side{grid-template-columns:minmax(0,1fr)}.px-subscription-current{flex-wrap:wrap}}", dv = ".download-workbench,.download-section{--download-text:var(--theme-main-text,#eeeae4);--download-muted:color-mix(in srgb, var(--download-text) 65%, transparent);--download-line:color-mix(in srgb, var(--download-text) 12%, transparent);--download-signal:var(--theme-control-solid,#fbf7f0);font:var(--type-md,13px)/1.5 var(--font-sans,Inter, \"Segoe UI\", \"Microsoft YaHei\", sans-serif);color:var(--download-text)}.download-workbench *,.download-section *{box-sizing:border-box}.download-sr-only{clip-path:inset(50%);white-space:nowrap;width:1px;height:1px;position:absolute;overflow:hidden}.download-workbench__heading,.download-section{width:min(100%,1080px);margin-inline:auto;padding-inline:32px}.download-workbench__heading{padding-block:28px 24px}.download-workbench__eyebrow{color:var(--download-muted);font-size:var(--type-2xs,10px);letter-spacing:.12em;align-items:center;gap:8px;font-weight:600;display:flex}.download-workbench__heading h1{font-size:var(--type-3xl,22px);letter-spacing:-.03em;margin:8px 0;font-weight:650;line-height:1.25}.download-workbench__heading p{color:var(--download-muted);font-size:var(--type-sm,12px);margin:0}.download-section__heading{flex-wrap:wrap;align-items:center;gap:8px 12px;min-height:40px;padding-block:4px 12px;display:flex}.download-section__heading h2{font-size:var(--type-md,13px);margin:0;font-weight:600}.download-section__hint{font-size:var(--type-sm,12px);color:var(--download-muted)}.download-section__heading>button:last-child{margin-inline-start:auto}.download-list{border-block-start:1px solid var(--download-line);margin:0;padding:0;list-style:none}.download-row{border-block-end:1px solid var(--download-line);grid-template-columns:36px minmax(0,1fr) auto;align-items:start;gap:8px 12px;min-inline-size:0;padding:16px 0;display:grid}.download-row__icon{border-radius:var(--radius-sm,6px);corner-shape:var(--sunday-g2-corner,superellipse(2));width:36px;height:36px;color:var(--download-muted);background:color-mix(in srgb, var(--download-text) 4%, transparent);place-items:center;display:grid}.download-row__body{min-width:0}.download-row__title{flex-wrap:wrap;align-items:baseline;gap:4px 8px;min-height:20px;display:flex}.download-row__title strong{font-size:var(--type-md,13px);overflow-wrap:anywhere;min-width:0;font-weight:550;line-height:1.5}.download-row__version{font-size:var(--type-xs,11px);color:var(--download-muted);font-weight:400}.download-row__meta{color:var(--download-muted);font-size:var(--type-xs,11px);overflow-wrap:anywhere;font-variant-numeric:tabular-nums;flex-wrap:wrap;align-items:center;gap:4px 12px;margin-block-start:2px;line-height:1.7;display:flex}.download-state{align-items:center;gap:4px;display:inline-flex}.download-state.is-error,.download-error{color:color-mix(in srgb, var(--red,#f5555d) 70%, var(--download-text))}.download-row__progress{color:var(--download-muted);font-size:var(--type-2xs,10px);font-variant-numeric:tabular-nums;align-items:center;gap:12px;padding-block-start:8px;line-height:1;display:flex}.download-row__progress>span{text-align:end;min-width:32px}.download-progress{appearance:none;width:100%;height:var(--interaction-progress-height,6px);border-radius:var(--interaction-track-radius,2px);corner-shape:round;background:color-mix(in srgb, var(--download-text) 12%, transparent);color:var(--download-signal);border:0;flex:1;display:block;overflow:hidden}.download-progress::-webkit-progress-bar{background:color-mix(in srgb, var(--download-text) 12%, transparent);border-radius:inherit;corner-shape:inherit}.download-progress::-webkit-progress-value{background:var(--download-signal);border-radius:inherit;corner-shape:inherit;transition:width .18s ease-out}.download-progress::-moz-progress-bar{background:var(--download-signal);border-radius:inherit;corner-shape:inherit}.download-row__actions{align-items:center;gap:4px;padding-block-start:2px;display:flex}.download-section .btn{gap:6px;font-family:inherit}.download-section .download-action{border-radius:var(--radius-sm,6px);corner-shape:var(--sunday-g2-corner,superellipse(2));min-height:32px;font-size:var(--type-sm,12px);padding:0 12px}.download-section .download-icon-button{border-radius:var(--radius-sm,6px);corner-shape:var(--sunday-g2-corner,superellipse(2));justify-content:center;align-items:center;width:32px;height:32px;padding:0;display:inline-flex}.download-section button:focus-visible{outline:2px solid var(--blue,#79bcff);outline-offset:3px}.download-error{font-size:var(--type-sm,12px);overflow-wrap:anywhere;margin:8px 0 0;line-height:1.6}.download-row__path{color:var(--download-muted);font-size:var(--type-xs,11px);overflow-wrap:anywhere;margin:4px 0 0}.download-files{padding-block:24px 32px}.download-composer{margin:0 0 16px}.download-composer__line{border-radius:var(--radius,12px);corner-shape:var(--sunday-g2-corner,superellipse(2));border:1px solid var(--download-line);background:var(--theme-composer-background);color:var(--theme-composer-text);align-items:center;gap:12px;padding:8px 8px 8px 12px;display:flex}.download-composer__line>svg{opacity:.65}.download-composer__line input{min-width:0;font:inherit;color:inherit;background:0 0;border:0;outline:0;flex:1;padding:6px 0}.download-composer__line input::placeholder{color:color-mix(in srgb, var(--theme-composer-text) 45%, transparent)}.download-composer.is-dragging .download-composer__line{outline:2px solid var(--blue);outline-offset:2px}.download-composer__footer{flex-wrap:wrap;justify-content:space-between;align-items:center;gap:0 12px;margin-block-start:4px;display:flex}.download-destination{color:var(--download-muted);font-size:var(--type-xs,11px);flex:220px;align-items:center;gap:6px;min-width:0;display:flex}.download-destination b{font:inherit;text-overflow:ellipsis;white-space:nowrap;overflow:hidden}.download-destination>:not(b){flex-shrink:0}.download-file-toolbar{flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;padding-block:0 16px;display:flex}.download-throughput{font-size:var(--type-xs,11px);font-variant-numeric:tabular-nums;color:var(--download-text);align-items:center;gap:6px;display:flex}.download-throughput>span{color:var(--download-muted)}.download-options{border-radius:var(--radius-sm,6px);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--theme-main-subtle-background);border:1px solid var(--download-line);margin-block:0 16px;padding:16px}.download-options .nx2-input{background:var(--theme-composer-background);color:var(--theme-composer-text)}.download-row__expanded{font-size:var(--type-sm,12px);color:var(--download-muted);grid-column:2/-1;gap:12px;padding-top:8px;display:grid}.download-detail-path{flex-wrap:wrap;gap:4px 12px;display:flex}.download-detail-path b{color:var(--download-text);overflow-wrap:anywhere;font-weight:400}.download-detail-controls{flex-wrap:wrap;align-items:center;gap:8px;display:flex}.download-detail-controls .ui-select{min-width:110px}.download-empty{color:var(--download-muted);justify-content:center;align-items:center;gap:16px;padding:32px 16px;display:flex}.download-empty strong{font-size:var(--type-md,13px);color:var(--download-text);font-weight:500}.download-empty p{font-size:var(--type-sm,12px);margin:4px 0 0}.download-spin{animation:1.4s linear infinite download-spin}@keyframes download-spin{to{transform:rotate(360deg)}}html.download-document,.download-document body,.download-document #app,.download-document #app>.nx-mount{height:auto;min-height:0;overflow:visible}.download-document #app{max-height:40000px;overflow:auto}.download-document .nx-app.nx2.nx2--downloads{height:auto;min-height:0;display:block;overflow:visible}.nx2--downloads .nx2-body{flex:none;padding:0;overflow:visible}.nx2--downloads .nx2-main{min-height:0}.nx2--downloads .nx2-banner{border-bottom:1px solid var(--download-line);background:0 0;margin-inline:32px;padding:12px 0}@media (width<=720px){.download-workbench__heading,.download-section{padding-inline:20px}.download-workbench__heading{padding-block:24px 20px}.download-row{gap:8px 12px}.download-row__actions{flex-wrap:wrap;justify-content:end}.download-throughput>span{display:none}}@media (width<=440px){.download-workbench__heading,.download-section{padding-inline:16px}.download-row{grid-template-columns:28px minmax(0,1fr) auto;gap:8px}.download-row__icon{background:0 0;width:28px;height:32px}.download-row__actions{max-width:72px}.managed-downloads .download-row__actions{max-width:112px}.managed-downloads .download-action{white-space:normal;text-align:center}.download-section .download-action{padding-inline:8px}.download-composer__line{gap:8px}.download-composer__line>svg{display:none}.download-row__meta{gap:2px 8px}}@media (prefers-reduced-motion:reduce){.download-spin{animation:none}.download-progress::-webkit-progress-value{transition:none}}@media (forced-colors:active){.download-progress{forced-color-adjust:none;color:highlight;background:canvas;border:1px solid canvastext}.download-progress::-webkit-progress-bar{background:canvas}.download-progress::-webkit-progress-value{background:highlight}.download-row__icon{border:1px solid canvastext}.download-section .btn{border:1px solid buttontext}}.download-row--focused{outline:1px solid color-mix(in srgb, currentColor 50%, transparent);outline-offset:-2px}", fv = ".download-join{color:var(--theme-main-text);border:1px solid var(--theme-main-border,currentColor);background:var(--theme-main-soft-background,transparent);border-radius:var(--radius,12px);corner-shape:superellipse(2);flex-wrap:wrap;align-items:center;gap:.625rem;padding:.625rem .75rem;animation:.18s cubic-bezier(.2,.7,.2,1) both download-join-in;display:flex}.download-join__icon{background:color-mix(in srgb, currentColor 8%, transparent);width:1.7rem;height:1.7rem;color:inherit;corner-shape:superellipse(2);border-radius:.52rem;flex:none;place-items:center;display:grid}.download-join[data-state=error] .download-join__icon{color:var(--red,inherit)}.download-join__copy{flex-flow:column;flex:7rem;gap:.16rem;min-width:0;display:flex}.download-join__copy strong{font-size:var(--type-sm,13px)}.download-join__name{white-space:nowrap;text-overflow:ellipsis;font-size:var(--type-xs,12px);overflow:hidden}.download-join__action{flex:none}@keyframes download-join-in{0%{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}@media (prefers-reduced-motion:reduce){.download-join{animation:none}}", pv = ".sunday-switch{--sunday-signal:var(--settings-control-solid,var(--theme-control-solid,var(--theme-control-background,#fbf7f0)));--sunday-signal-ink:var(--settings-control-text,var(--theme-control-text,#2e3138));--sunday-area-text:var(--settings-main-text,var(--theme-main-text,#f2efeb));--sunday-w:40px;--sunday-h:24px;--sunday-pad:3px;--sunday-thumb:16px;--sunday-travel:calc(var(--sunday-w) - 2px - (var(--sunday-pad) * 2) - var(--sunday-thumb));cursor:pointer;flex:none;align-items:center;display:inline-flex;position:relative}.sunday-switch--sm{--sunday-w:34px;--sunday-h:20px;--sunday-pad:2px;--sunday-thumb:14px;--sunday-travel:calc(var(--sunday-w) - 2px - (var(--sunday-pad) * 2) - var(--sunday-thumb))}.sunday-switch__input{z-index:2;opacity:0;cursor:pointer;width:100%;height:100%;margin:0;position:absolute;inset:0}.sunday-switch__input:disabled{cursor:not-allowed}.sunday-switch__track{width:var(--sunday-w);height:var(--sunday-h);border:1px solid color-mix(in srgb, var(--sunday-area-text) 18%, transparent);border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--sunday-area-text) 6%, transparent);transition:background-color var(--dur-base) var(--ease-out), border-color var(--dur-base) var(--ease-out);flex:none;position:relative}.sunday-switch__thumb{top:var(--sunday-pad);left:var(--sunday-pad);width:var(--sunday-thumb);height:var(--sunday-thumb);border-radius:calc(var(--radius-sm) / 2);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--sunday-area-text) 46%, transparent);transition:transform var(--dur-slow) var(--ease-out), background-color var(--dur-base) var(--ease-out);position:absolute}.sunday-switch:hover .sunday-switch__track{border-color:color-mix(in srgb, var(--sunday-area-text) 32%, transparent)}.sunday-switch:hover .sunday-switch__thumb{background:color-mix(in srgb, var(--sunday-area-text) 62%, transparent)}.sunday-switch__input:checked+.sunday-switch__track{border-color:var(--sunday-signal);background:var(--sunday-signal)}.sunday-switch__input:checked+.sunday-switch__track .sunday-switch__thumb{background:var(--sunday-signal-ink);transform:translateX(var(--sunday-travel))}.sunday-switch:hover .sunday-switch__input:checked+.sunday-switch__track{border-color:color-mix(in srgb, var(--sunday-signal) 92%, var(--sunday-signal-ink));background:color-mix(in srgb, var(--sunday-signal) 92%, var(--sunday-signal-ink))}.sunday-switch__input:focus-visible+.sunday-switch__track{outline:2px solid var(--blue);outline-offset:2px}.sunday-switch:has(.sunday-switch__input:disabled){cursor:not-allowed}.sunday-switch__input:disabled+.sunday-switch__track{border-color:color-mix(in srgb, var(--sunday-area-text) 10%, transparent);background:color-mix(in srgb, var(--sunday-area-text) 4%, transparent)}.sunday-switch__input:disabled+.sunday-switch__track .sunday-switch__thumb{background:color-mix(in srgb, var(--sunday-area-text) 24%, transparent)}.sunday-switch__input:disabled:checked+.sunday-switch__track{border-color:color-mix(in srgb, var(--sunday-area-text) 12%, transparent);background:color-mix(in srgb, var(--sunday-area-text) 12%, transparent)}.sunday-switch__input:disabled:checked+.sunday-switch__track .sunday-switch__thumb{background:color-mix(in srgb, var(--sunday-area-text) 44%, transparent);transform:translateX(var(--sunday-travel))}.sunday-switch__label{color:inherit;font-size:inherit;white-space:nowrap;margin-inline-start:var(--space-2);line-height:1.3}@media (prefers-reduced-motion:reduce){.sunday-switch__track,.sunday-switch__thumb{transition:none}}.btn{justify-content:center;align-items:center;gap:var(--space-1);font:inherit;white-space:nowrap;cursor:pointer;transition:background-color var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out), filter var(--dur-fast) var(--ease-out), transform var(--dur-fast) var(--ease-out);border:1px solid #0000;display:inline-flex}.btn:disabled{opacity:.45;cursor:default}.btn:not(:disabled):active{transform:translateY(1px)}.btn--secondary,.btn--primary,.btn--quiet{corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:12px;min-height:32px;padding:8px 11px;font-size:13px}.btn--primary{background:var(--settings-control-solid,var(--theme-control-solid,#fbf7f0));color:var(--settings-control-text,var(--theme-control-text,#2e3138))}.btn--primary.btn--material{background:var(--settings-control-background,var(--theme-control-background,var(--theme-control-solid,#fbf7f0)));background-image:var(--theme-control-image,none);background-size:var(--theme-control-image-size,auto);background-repeat:var(--theme-control-image-repeat,no-repeat);-webkit-backdrop-filter:var(--theme-control-glass-filter,none);backdrop-filter:var(--theme-control-glass-filter,none);background-position:50%}.btn--primary:hover:not(:disabled){filter:brightness(.94)}.btn--secondary{background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-hover), transparent);color:var(--settings-main-text,var(--theme-main-text,#f2efeb))}.btn--secondary:hover:not(:disabled){background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-active), transparent)}.btn--secondary:active:not(:disabled){background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-press), transparent)}:is(.btn--quiet,.btn--ghost){color:var(--settings-main-text,var(--theme-main-text,#f2efeb));background:0 0}:is(.btn--quiet,.btn--ghost):hover:not(:disabled){background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-hover), transparent)}:is(.btn--quiet,.btn--ghost):active:not(:disabled){background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-active), transparent)}.btn--ghost{border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));min-height:32px;padding:0 7px;font-size:12px}.btn--danger{color:color-mix(in srgb, var(--red) 55%, var(--settings-main-text,var(--theme-main-text,#f2efeb)))}.btn--danger:hover:not(:disabled){color:color-mix(in srgb, var(--red) 55%, var(--settings-main-text,var(--theme-main-text,#f2efeb)));background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-hover), transparent)}.btn.btn--sm{border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));min-height:30px;padding:0 14px;font-size:12px}@media (prefers-reduced-motion:reduce){.btn{transition:none}.btn:not(:disabled):active{transform:none}}.sunday-checkbox{--checkbox-size:16px;--checkbox-area-text:var(--settings-main-text,var(--theme-main-text,#f2efeb));appearance:none;box-sizing:border-box;width:var(--checkbox-size);height:var(--checkbox-size);min-width:var(--checkbox-size);border:1px solid color-mix(in srgb, var(--checkbox-area-text) 30%, transparent);border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--checkbox-area-text) 6%, transparent);cursor:pointer;flex:none;place-content:center;margin:0;padding:0;display:inline-grid}.sunday-checkbox:after{content:\"\";width:calc(var(--checkbox-size) * .44);height:calc(var(--checkbox-size) * .22);border-left:2px solid var(--settings-control-text,var(--theme-control-text,#2e3138));border-bottom:2px solid var(--settings-control-text,var(--theme-control-text,#2e3138));transform:rotate(-45deg)translateY(-1px)scale(0)}.sunday-checkbox:not(:checked):not(:disabled):hover{background:color-mix(in srgb, var(--checkbox-area-text) var(--alpha-hover), transparent)}.sunday-checkbox:not(:checked):not(:disabled):active{background:color-mix(in srgb, var(--checkbox-area-text) var(--alpha-active), transparent)}.sunday-checkbox:checked{border-color:var(--settings-control-solid,var(--theme-control-solid,#fbf7f0));background:var(--settings-control-solid,var(--theme-control-solid,#fbf7f0))}.sunday-checkbox:checked:after{transform:rotate(-45deg)translateY(-1px)scale(1)}.sunday-checkbox:focus-visible{outline:2px solid var(--blue);outline-offset:2px}.sunday-checkbox:disabled{opacity:.45;cursor:not-allowed}.sunday-segmented{--sunday-signal:var(--settings-control-solid,var(--theme-control-solid,var(--theme-control-background,#fbf7f0)));--sunday-signal-ink:var(--settings-control-text,var(--theme-control-text,#2e3138));--sunday-area-text:var(--settings-main-text,var(--theme-main-text,#f2efeb));border:1px solid color-mix(in srgb, var(--sunday-area-text) var(--alpha-active), transparent);border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--sunday-area-text) 4%, transparent);isolation:isolate;width:fit-content;max-width:100%;padding:2px;display:inline-flex;position:relative}.sunday-segmented__indicator{z-index:0;border-radius:calc(var(--radius-sm) - 2px);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--sunday-signal);opacity:0;pointer-events:none;width:0;height:calc(100% - 4px);position:absolute;top:2px;left:0}.sunday-segmented[data-ready=true] .sunday-segmented__indicator{opacity:1;transition:transform var(--dur-slow) var(--ease-emphasized), width var(--dur-slow) var(--ease-emphasized), opacity var(--dur-fast) linear}.sunday-segmented__item{z-index:1;height:var(--interaction-height-sm);padding:0 var(--space-3);border-radius:calc(var(--radius-sm) - 2px);corner-shape:var(--sunday-g2-corner,superellipse(2));color:color-mix(in srgb, var(--sunday-area-text) 66%, transparent);font:inherit;white-space:nowrap;cursor:pointer;transition:color var(--dur-base) var(--ease-out);background:0 0;border:0;font-size:12px;font-weight:650;line-height:1;position:relative}.sunday-segmented__item:hover{color:var(--sunday-area-text)}.sunday-segmented__item[aria-checked=true]{color:var(--sunday-signal-ink)}.sunday-segmented__item:focus-visible{outline:2px solid var(--blue);outline-offset:2px}.sunday-segmented:not([data-ready=true]) .sunday-segmented__item[aria-checked=true]{background:var(--sunday-signal);color:var(--sunday-signal-ink)}.sunday-range{--sunday-signal:var(--settings-control-solid,var(--theme-control-solid,var(--theme-control-background,#fbf7f0)));--sunday-signal-ink:var(--settings-control-text,var(--theme-control-text,#2e3138));--sunday-area-text:var(--settings-main-text,var(--theme-main-text,#f2efeb));gap:var(--space-2);width:100%;min-width:0;display:grid}.sunday-range--bare{flex:auto;width:auto;display:block}.sunday-range__head{justify-content:space-between;align-items:baseline;gap:var(--space-3);display:flex}.sunday-range__label{color:color-mix(in srgb, var(--sunday-area-text) 72%, transparent);font-size:12px;font-weight:500}.sunday-range__value{color:var(--sunday-area-text);font-family:var(--font-mono);font-variant-numeric:tabular-nums;font-size:11px}.sunday-range__track{height:18px;position:relative}.sunday-range__track:before{content:\"\";height:var(--interaction-track);border-radius:var(--interaction-track-radius);corner-shape:round;background:color-mix(in srgb, var(--sunday-area-text) 16%, transparent);position:absolute;top:50%;left:0;right:0;transform:translateY(-50%)}.sunday-range__fill{width:var(--sunday-range-fill,0%);height:var(--interaction-track);border-radius:var(--interaction-track-radius);corner-shape:round;background:var(--sunday-signal);position:absolute;top:50%;left:0;transform:translateY(-50%)}.sunday-range__input{z-index:1;cursor:pointer;appearance:none;background:0 0;width:100%;height:18px;margin:0;display:block;position:relative}.sunday-range__input:focus{outline:none}.sunday-range__input::-webkit-slider-runnable-track{background:0 0;height:18px}.sunday-range__input::-webkit-slider-thumb{box-sizing:border-box;width:var(--interaction-thumb);height:var(--interaction-thumb);border:1.5px solid var(--sunday-signal-ink);corner-shape:round;background:var(--sunday-signal);cursor:pointer;appearance:none;transition:border-color var(--dur-base) var(--ease-out);border-radius:50%;margin-top:1px}.sunday-range__input:focus-visible::-webkit-slider-thumb{outline:2px solid var(--blue);outline-offset:2px}.sunday-range__input::-moz-range-track{background:0 0;height:18px}.sunday-range__input::-moz-range-thumb{box-sizing:border-box;width:var(--interaction-thumb);height:var(--interaction-thumb);border:1.5px solid var(--sunday-signal-ink);corner-shape:round;background:var(--sunday-signal);cursor:pointer;border-radius:50%}@supports ((-moz-appearance:none)){.sunday-range__input:focus-visible{border-radius:var(--radius-sm);corner-shape:round;outline:2px solid var(--blue);outline-offset:4px}}:is(.sunday-range:has(.sunday-range__input:disabled) .sunday-range__label,.sunday-range:has(.sunday-range__input:disabled) .sunday-range__value){color:color-mix(in srgb, var(--sunday-area-text) 45%, transparent)}.sunday-range:has(.sunday-range__input:disabled) .sunday-range__fill{background:color-mix(in srgb, var(--sunday-area-text) 16%, transparent)}.sunday-range__input:disabled{cursor:not-allowed}.sunday-range__input:disabled::-webkit-slider-thumb{border-color:color-mix(in srgb, var(--sunday-area-text) 24%, transparent);background:color-mix(in srgb, var(--sunday-area-text) 8%, transparent);cursor:not-allowed}.sunday-range__input:disabled::-moz-range-thumb{border-color:color-mix(in srgb, var(--sunday-area-text) 24%, transparent);background:color-mix(in srgb, var(--sunday-area-text) 8%, transparent)}.sunday-progress{width:100%;height:var(--interaction-progress-height);border-radius:var(--interaction-track-radius);corner-shape:round;background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) 14%, transparent);position:relative;overflow:hidden}.sunday-progress__fill{border-radius:inherit;corner-shape:inherit;background:var(--settings-control-solid,var(--theme-control-solid,var(--theme-control-background,#fbf7f0)));width:0;height:100%;transition:width var(--dur-slow) var(--ease-out);display:block}.sunday-progress--indeterminate .sunday-progress__fill{animation:1.4s ease-in-out infinite alternate sunday-progress-indeterminate}.sunday-motion-preview-reduced .sunday-progress--indeterminate .sunday-progress__fill{animation:none}@keyframes sunday-progress-indeterminate{0%{transform:translate(0)}to{transform:translate(185.7%)}}:where(.btn--secondary,.btn--ghost,.btn-primary,.btn-primary-sm){transition:transform var(--dur-fast) var(--ease-out)}:where(.btn--secondary,.btn--ghost,.btn-primary,.btn-primary-sm):not(:disabled):active{transform:translateY(1px)}@media (prefers-reduced-motion:reduce){.sunday-progress--indeterminate .sunday-progress__fill{animation:none}.sunday-segmented__indicator,.sunday-segmented__item,.sunday-progress__fill{transition:none}.sunday-range__input::-webkit-slider-thumb{transition:none}:where(.btn--secondary,.btn--ghost,.btn-primary,.btn-primary-sm):not(:disabled):active{transform:none}}", mv = ".btn{justify-content:center;align-items:center;gap:var(--space-1);font:inherit;white-space:nowrap;cursor:pointer;transition:background-color var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out), filter var(--dur-fast) var(--ease-out), transform var(--dur-fast) var(--ease-out);border:1px solid #0000;display:inline-flex}.btn:disabled{opacity:.45;cursor:default}.btn:not(:disabled):active{transform:translateY(1px)}.btn--secondary,.btn--primary,.btn--quiet{corner-shape:var(--sunday-g2-corner,superellipse(2));border-radius:12px;min-height:32px;padding:8px 11px;font-size:13px}.btn--primary{background:var(--settings-control-solid,var(--theme-control-solid,#fbf7f0));color:var(--settings-control-text,var(--theme-control-text,#2e3138))}.btn--primary.btn--material{background:var(--settings-control-background,var(--theme-control-background,var(--theme-control-solid,#fbf7f0)));background-image:var(--theme-control-image,none);background-size:var(--theme-control-image-size,auto);background-repeat:var(--theme-control-image-repeat,no-repeat);-webkit-backdrop-filter:var(--theme-control-glass-filter,none);backdrop-filter:var(--theme-control-glass-filter,none);background-position:50%}.btn--primary:hover:not(:disabled){filter:brightness(.94)}.btn--secondary{background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-hover), transparent);color:var(--settings-main-text,var(--theme-main-text,#f2efeb))}.btn--secondary:hover:not(:disabled){background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-active), transparent)}.btn--secondary:active:not(:disabled){background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-press), transparent)}:is(.btn--quiet,.btn--ghost){color:var(--settings-main-text,var(--theme-main-text,#f2efeb));background:0 0}:is(.btn--quiet,.btn--ghost):hover:not(:disabled){background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-hover), transparent)}:is(.btn--quiet,.btn--ghost):active:not(:disabled){background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-active), transparent)}.btn--ghost{border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));min-height:32px;padding:0 7px;font-size:12px}.btn--danger{color:color-mix(in srgb, var(--red) 55%, var(--settings-main-text,var(--theme-main-text,#f2efeb)))}.btn--danger:hover:not(:disabled){color:color-mix(in srgb, var(--red) 55%, var(--settings-main-text,var(--theme-main-text,#f2efeb)));background:color-mix(in srgb, var(--settings-main-text,var(--theme-main-text,#f2efeb)) var(--alpha-hover), transparent)}.btn.btn--sm{border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));min-height:30px;padding:0 14px;font-size:12px}@media (prefers-reduced-motion:reduce){.btn{transition:none}.btn:not(:disabled):active{transform:none}}", hv = ".sunday-switch{--sunday-signal:var(--settings-control-solid,var(--theme-control-solid,var(--theme-control-background,#fbf7f0)));--sunday-signal-ink:var(--settings-control-text,var(--theme-control-text,#2e3138));--sunday-area-text:var(--settings-main-text,var(--theme-main-text,#f2efeb));--sunday-w:40px;--sunday-h:24px;--sunday-pad:3px;--sunday-thumb:16px;--sunday-travel:calc(var(--sunday-w) - 2px - (var(--sunday-pad) * 2) - var(--sunday-thumb));cursor:pointer;flex:none;align-items:center;display:inline-flex;position:relative}.sunday-switch--sm{--sunday-w:34px;--sunday-h:20px;--sunday-pad:2px;--sunday-thumb:14px;--sunday-travel:calc(var(--sunday-w) - 2px - (var(--sunday-pad) * 2) - var(--sunday-thumb))}.sunday-switch__input{z-index:2;opacity:0;cursor:pointer;width:100%;height:100%;margin:0;position:absolute;inset:0}.sunday-switch__input:disabled{cursor:not-allowed}.sunday-switch__track{width:var(--sunday-w);height:var(--sunday-h);border:1px solid color-mix(in srgb, var(--sunday-area-text) 18%, transparent);border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--sunday-area-text) 6%, transparent);transition:background-color var(--dur-base) var(--ease-out), border-color var(--dur-base) var(--ease-out);flex:none;position:relative}.sunday-switch__thumb{top:var(--sunday-pad);left:var(--sunday-pad);width:var(--sunday-thumb);height:var(--sunday-thumb);border-radius:calc(var(--radius-sm) / 2);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--sunday-area-text) 46%, transparent);transition:transform var(--dur-slow) var(--ease-out), background-color var(--dur-base) var(--ease-out);position:absolute}.sunday-switch:hover .sunday-switch__track{border-color:color-mix(in srgb, var(--sunday-area-text) 32%, transparent)}.sunday-switch:hover .sunday-switch__thumb{background:color-mix(in srgb, var(--sunday-area-text) 62%, transparent)}.sunday-switch__input:checked+.sunday-switch__track{border-color:var(--sunday-signal);background:var(--sunday-signal)}.sunday-switch__input:checked+.sunday-switch__track .sunday-switch__thumb{background:var(--sunday-signal-ink);transform:translateX(var(--sunday-travel))}.sunday-switch:hover .sunday-switch__input:checked+.sunday-switch__track{border-color:color-mix(in srgb, var(--sunday-signal) 92%, var(--sunday-signal-ink));background:color-mix(in srgb, var(--sunday-signal) 92%, var(--sunday-signal-ink))}.sunday-switch__input:focus-visible+.sunday-switch__track{outline:2px solid var(--blue);outline-offset:2px}.sunday-switch:has(.sunday-switch__input:disabled){cursor:not-allowed}.sunday-switch__input:disabled+.sunday-switch__track{border-color:color-mix(in srgb, var(--sunday-area-text) 10%, transparent);background:color-mix(in srgb, var(--sunday-area-text) 4%, transparent)}.sunday-switch__input:disabled+.sunday-switch__track .sunday-switch__thumb{background:color-mix(in srgb, var(--sunday-area-text) 24%, transparent)}.sunday-switch__input:disabled:checked+.sunday-switch__track{border-color:color-mix(in srgb, var(--sunday-area-text) 12%, transparent);background:color-mix(in srgb, var(--sunday-area-text) 12%, transparent)}.sunday-switch__input:disabled:checked+.sunday-switch__track .sunday-switch__thumb{background:color-mix(in srgb, var(--sunday-area-text) 44%, transparent);transform:translateX(var(--sunday-travel))}.sunday-switch__label{color:inherit;font-size:inherit;white-space:nowrap;margin-inline-start:var(--space-2);line-height:1.3}@media (prefers-reduced-motion:reduce){.sunday-switch__track,.sunday-switch__thumb{transition:none}}", gv = ".ui-select{--ui-select-arrow-inset:11px;--ui-select-arrow-size:7px;--ui-select-arrow-gap:var(--space-1);min-width:0;position:relative}.ui-select-trigger{border:1px solid color-mix(in srgb, var(--settings-control-text,var(--theme-control-text,#f4f1ec)) 12%, transparent);border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb, var(--settings-control-solid,var(--theme-control-solid,#242424)) 70%, transparent);width:100%;min-height:32px;color:var(--settings-control-text,var(--theme-control-text,#f4f1ec));padding:0 calc(var(--ui-select-arrow-inset) + var(--ui-select-arrow-size) + var(--ui-select-arrow-gap)) 0 var(--space-2);text-align:left;align-items:center;font-size:13px;display:inline-flex}.ui-select-trigger:disabled{opacity:.45;cursor:default}.ui-select-trigger span:first-child{white-space:nowrap;text-overflow:ellipsis;min-width:0;overflow:hidden}.ui-select-arrow{right:var(--ui-select-arrow-inset);width:var(--ui-select-arrow-size);height:var(--ui-select-arrow-size);opacity:.7;transition:transform var(--dur-fast) var(--ease-out);border-bottom:1.5px solid;border-right:1.5px solid;position:absolute;top:50%;transform:translateY(-65%)rotate(45deg)}.ui-select.open .ui-select-arrow{transform:translateY(-35%)rotate(225deg)}.ui-select-menu{z-index:var(--ui-select-layer,var(--z-popover,60));border:1px solid color-mix(in srgb, currentColor 12%, transparent);border-radius:var(--radius);corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--settings-control-solid,var(--theme-control-background,#242424));max-height:320px;color:var(--settings-control-text,var(--theme-control-text,#f4f1ec));box-shadow:var(--shadow-md);transform-origin:top;gap:4px;padding:6px;display:grid;position:fixed;top:0;left:0;overflow:auto}.ui-select-menu--up{transform-origin:bottom}.ui-select-group{gap:2px;display:grid}.ui-select-group+.ui-select-group{border-top:1px solid color-mix(in srgb, currentColor 12%, transparent);margin-top:6px;padding-top:6px}.ui-select-group-label{color:color-mix(in srgb, currentColor 72%, transparent);white-space:nowrap;text-overflow:ellipsis;padding:4px 9px 3px;font-size:12px;font-weight:700;line-height:1.35;overflow:hidden}.ui-select-option{min-height:30px;color:inherit;text-align:left;white-space:nowrap;text-overflow:ellipsis;background:0 0;border:0;border-radius:0;padding:5px 9px;font-size:13px;line-height:1.35;display:block;position:relative;overflow:hidden}.ui-select-menu:not(.ui-select-menu--directory),.ui-select-menu:not(.ui-select-menu--directory) .ui-select-group{grid-template-columns:minmax(0,1fr);min-width:0}.ui-select-menu:not(.ui-select-menu--directory) .ui-select-option{white-space:normal;overflow-wrap:break-word;overflow-wrap:anywhere;text-overflow:clip}.ui-select-option:before{content:\"\";pointer-events:none;-webkit-mask-image:linear-gradient(to right, #0003 0, #000 var(--row-fade), #000 calc(100% - var(--row-fade)), #0003 100%);-webkit-mask-image:linear-gradient(to right, #0003 0, #000 var(--row-fade), #000 calc(100% - var(--row-fade)), #0003 100%);mask-image:linear-gradient(to right, #0003 0, #000 var(--row-fade), #000 calc(100% - var(--row-fade)), #0003 100%);background:0 0;border-radius:0;position:absolute;inset:0}.ui-select-option:hover:before,.ui-select-option:focus-visible:before{background:color-mix(in srgb, currentColor var(--alpha-hover), transparent)}.ui-select-option:focus-visible{outline:var(--focus-ring-width,2px) solid var(--settings-control-text,var(--theme-control-text,var(--focus-ring-color,var(--blue))));outline-offset:calc(-1 * var(--focus-ring-width,2px));border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2))}.ui-select-option.active:before{background:color-mix(in srgb, currentColor var(--alpha-active), transparent)}.ui-select-option.active.active-accent{color:var(--green,#32d17d);background:0 0}.ui-select-option.separator-before{margin-top:7px;position:relative}.ui-select-option.separator-before:after{content:\"\";background:color-mix(in srgb, currentColor 16%, transparent);height:1px;position:absolute;top:-4px;left:9px;right:9px}.ui-select-option.disabled{opacity:.45;cursor:default}@media (prefers-reduced-motion:reduce){.ui-select-arrow{transition:none}}.ui-select-search-row{z-index:1;background:inherit;padding-block:2px 6px;position:sticky;top:-6px}.ui-select-search{box-sizing:border-box;width:100%;min-height:32px;color:inherit;background:color-mix(in srgb, currentColor 6%, transparent);border:1px solid color-mix(in srgb, currentColor 18%, transparent);border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));font:inherit;padding-inline:8px}.ui-select-menu--search{scroll-padding-top:44px}.ui-select-menu--directory{overscroll-behavior:contain;scrollbar-width:thin;grid-template-columns:minmax(0,1fr);align-content:start;scroll-padding-top:56px}.ui-select-menu--directory .ui-select-search-row{align-items:center;padding:4px 2px 8px;display:flex}.ui-select-menu--directory .ui-select-search-row>svg,.ui-select-menu--directory .ui-select-search-row>span{pointer-events:none;color:color-mix(in srgb, currentColor 72%, transparent);position:absolute}.ui-select-menu--directory .ui-select-search-row>svg{left:13px}.ui-select-menu--directory .ui-select-search-row>span{font-variant-numeric:tabular-nums;font-size:12px;right:13px}.ui-select-menu--directory .ui-select-search{border:1px solid #0000;outline:none;min-height:38px;padding-inline:33px 46px;font-size:13px}.ui-select-menu--directory .ui-select-search::placeholder{color:color-mix(in srgb, currentColor 68%, transparent)}.ui-select-menu--directory .ui-select-search:focus{border-color:color-mix(in srgb, currentColor 40%, transparent)}.ui-select-menu--directory .ui-select-group{grid-template-columns:minmax(0,1fr);min-width:0}.ui-select-menu--directory .ui-select-group-label{padding-block:7px 4px;font-weight:500}.ui-select-menu--directory .ui-select-option{border-radius:var(--radius-sm);corner-shape:var(--sunday-g2-corner,superellipse(2));min-height:36px;padding:7px 11px;scroll-margin-top:4px}.ui-select-menu--directory .ui-select-option:before{display:none}.ui-select-menu--directory .ui-select-option:hover{background:color-mix(in srgb, currentColor 5%, transparent)}.ui-select-menu--directory .ui-select-option.active{background:color-mix(in srgb, currentColor 10%, transparent)}.ui-select-menu--directory .ui-select-option:focus-visible{outline-offset:-2px;outline:1px solid}.ui-select-caption{justify-content:space-between;align-items:baseline;gap:10px;display:flex}.ui-select-caption>span,.ui-select-option[data-secondary]:after{white-space:nowrap;text-overflow:ellipsis;overflow:hidden}.ui-select-caption:after,.ui-select-option[data-secondary]:after{color:color-mix(in srgb, currentColor 72%, transparent);font-size:11.5px;font-weight:400}.ui-select-caption:after{content:attr(data-meta);font-variant-numeric:tabular-nums}.ui-select-option[data-secondary]:after{content:attr(data-secondary);margin-top:2px;display:block}.ui-select-more{color:inherit;font:inherit;background:0 0;border:0;padding:10px}.ui-select-menu--inline{z-index:auto;background:var(--settings-main-solid,var(--theme-main-background));height:100%;max-height:none;color:inherit;box-shadow:none;border:none;border-radius:0;padding:0 8px 0 0;position:relative;inset:auto}.ui-select-menu--inline .ui-select-search-row{top:0}";
//#endregion
//#region ../src/lamtools_core/plugins/bundled/network-exploration/ui/src/page.mjs
function _v(e, t) {
	if (t.addStyle) return t.addStyle(`${mv}\n${lv}\n${hv}\n${gv}\n${uv}\n${pv}\n${dv}\n${fv}`);
	let n = e.ownerDocument, r = n.createElement("style");
	return r.nonce = n.querySelector("style[nonce]")?.nonce || "", r.dataset.networkPluginStyle = "true", r.textContent = `${mv}\n${lv}\n${hv}\n${gv}\n${uv}\n${pv}\n${dv}\n${fv}`, n.head.append(r), () => r.remove();
}
function vv(e, t) {
	return bv(e, t, Y_);
}
function yv(e, t) {
	return bv(e, t, cv);
}
function bv(e, t, n) {
	let r = _v(e, t), i = !1, a = document.createElement("div");
	a.className = n === cv ? "nx-mount nx-mount--quick" : "nx-mount", a.addEventListener("click", (e) => {
		let t = e.target.closest?.("button"), n = t?.form;
		e.defaultPrevented || t?.type !== "submit" || !n || !a.contains(n) || (e.preventDefault(), !t.disabled && n.reportValidity() && n.dispatchEvent(new SubmitEvent("submit", {
			submitter: t,
			bubbles: !0,
			cancelable: !0
		})));
	}), e.append(a), xv++;
	let o = e.closest(".split-plugin-page");
	o?.classList.add("nx-host");
	let s = e.closest(".workspace-main");
	s?.classList.add("nx-plugin-full");
	let c = ks(n, { context: t });
	c.config.idPrefix = `network-${xv}`;
	let l = () => {
		i || (i = !0, t.signal?.removeEventListener("abort", l), c.unmount(), r(), a.remove(), o?.classList.remove("nx-host"), s?.classList.remove("nx-plugin-full"));
	};
	try {
		c.mount(a);
	} catch (e) {
		throw l(), e;
	}
	return t.signal?.addEventListener("abort", l, { once: !0 }), l;
}
var xv = 0;
//#endregion
export { vv as mount, yv as mountQuick, Hs as setLanguage };
