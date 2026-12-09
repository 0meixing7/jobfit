/**
 * 标签表的**类型收敛层**。
 *
 * 为什么需要这一层：`lib/domain.js` 是纯 JS（`checkJs: false`），里面的映射表是
 * `Object.freeze({ todo: '待投', applied: '已投', … })`，TS 会把它推成
 * `Readonly<{ todo: "待投"; applied: "已投"; … }>` —— **键是字面量、没有字符串索引签名**。
 * 于是只要索引表达式的类型是 `string`（`Object.keys()` 的返回、`transitions.map((s: string) => …)`
 * 的参数）或 `any`（JSDoc `any[]` 元素），就会在 strict 下报 TS7053。
 *
 * 在 TSX 里直接写 `STATUS_LABELS[status as ApplicationStatus]` 也能过，但那样每个调用点都会
 * 散落一个 `as`。这里一次性收敛成显式 `Record<联合类型, string>`：键集合由联合类型约束，
 * 索引时不需要 `as`，漏键/错键在编译期就会报错（比 `as any` 强）。
 *
 * 注意：这里只是**类型**声明，运行时仍是 domain.js 里同一份对象，没有复制、没有改值。
 */

import { DIMENSION_LABELS, SEVERITY_LABELS, STATUS_LABELS } from './domain.js';
import type { ApplicationStatus, Dimension, Severity } from './types';

/** 契约 §1.5 的 6 个状态 → 中文列名 */
export const STATUS_LABEL: Readonly<Record<ApplicationStatus, string>> = STATUS_LABELS;

/** 契约 §5.5 的 4 个 severity → 中文 */
export const SEVERITY_LABEL: Readonly<Record<Severity, string>> = SEVERITY_LABELS;

/** 契约 §5.2 的 5 个分项 → 中文 */
export const DIMENSION_LABEL: Readonly<Record<Dimension, string>> = DIMENSION_LABELS;
