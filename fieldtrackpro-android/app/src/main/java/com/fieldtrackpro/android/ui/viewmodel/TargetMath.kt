package com.fieldtrackpro.android.ui.viewmodel

import com.fieldtrackpro.android.data.model.OutletTargetDto
import com.fieldtrackpro.android.data.model.PlanTargetDto
import com.fieldtrackpro.android.utils.MoneyFormat
import java.math.BigDecimal
import java.math.RoundingMode
import java.util.Locale

/**
 * Release 3.5: the field officer splits HIS OWN monthly target (set by his Team Leader / the admin) across his outlets,
 * outlet by outlet - from "Add visit" or from the Targets tab of the monthly plan. The server enforces every rule (total
 * <= his target, past / closed month read-only) and its message is shown as-is when it refuses; this is only the math
 * the phone shows while typing.
 */

/** What is typed for one outlet. Blank = 0. */
data class TargetEntry(val sales: String = "", val current: String = "", val old: String = "") {
    val isZero: Boolean get() = listOf(sales, current, old).all { TargetMath.amount(it).signum() == 0 }
}

/** Monthly target minus what is split across outlets, per field (negative = over the target). */
data class PlanLeft(val sales: BigDecimal, val current: BigDecimal, val old: BigDecimal) {
    val over: Boolean get() = sales.signum() < 0 || current.signum() < 0 || old.signum() < 0
    val done: Boolean get() = sales.signum() == 0 && current.signum() == 0 && old.signum() == 0
    val collection: BigDecimal get() = current + old
}

/** One month of the target history (own target, or the team's for a Team Leader). */
data class TargetMonthPoint(
    val year: Int,
    val month: Int,
    val set: Boolean,
    val salesTarget: BigDecimal,
    val salesAchieved: BigDecimal,
    val collectionTarget: BigDecimal,
    val collectionAchieved: BigDecimal,
) {
    val salesPct: Int? get() = TargetMath.pct(salesAchieved, salesTarget)
    val collectionPct: Int? get() = TargetMath.pct(collectionAchieved, collectionTarget)
}

object TargetMath {
    fun amount(text: String?): BigDecimal = MoneyFormat.parse(text)?.takeIf { it.signum() >= 0 } ?: BigDecimal.ZERO

    /** Keeps digits and one dot, at most two decimals (what a rupee amount can be). */
    fun sanitize(input: String): String {
        val cleaned = input.filter { it.isDigit() || it == '.' }
        val dot = cleaned.indexOf('.')
        val noExtraDots = if (dot < 0) cleaned else cleaned.substring(0, dot + 1) + cleaned.substring(dot + 1).replace(".", "")
        val d = noExtraDots.indexOf('.')
        return (if (d >= 0 && noExtraDots.length > d + 3) noExtraDots.substring(0, d + 3) else noExtraDots).take(14)
    }

    /** "25000.00" -> "25000" for editing; 0 -> "" (an empty box). */
    fun plain(v: String?): String {
        val a = amount(v)
        if (a.signum() == 0) return ""
        return a.stripTrailingZeros().let { if (it.scale() < 0) it.setScale(0) else it }.toPlainString()
    }

    fun entryOf(t: OutletTargetDto?): TargetEntry =
        if (t == null) TargetEntry() else TargetEntry(plain(t.salesTarget), plain(t.currentCollectionTarget), plain(t.oldOutstandingCollectionTarget))

    /**
     * What is left of [target] if [customerId] gets [entry] and every other outlet keeps its saved target.
     * [rows] = the saved outlet targets of the month.
     */
    fun leftWith(target: PlanTargetDto, rows: Collection<OutletTargetDto>, customerId: String?, entry: TargetEntry?): PlanLeft {
        val others = rows.filter { it.customerId != customerId }
        return PlanLeft(
            sales = amount(target.salesGoal) - others.sumOf { amount(it.salesTarget) } - amount(entry?.sales),
            current = amount(target.currentCollectionGoal) - others.sumOf { amount(it.currentCollectionTarget) } - amount(entry?.current),
            old = amount(target.oldOutstandingCollectionGoal) - others.sumOf { amount(it.oldOutstandingCollectionTarget) } - amount(entry?.old),
        )
    }

    /** True when [entry] differs from the saved target [saved] (blank == 0). */
    fun changed(saved: OutletTargetDto?, entry: TargetEntry): Boolean =
        amount(entry.sales).compareTo(amount(saved?.salesTarget)) != 0 ||
            amount(entry.current).compareTo(amount(saved?.currentCollectionTarget)) != 0 ||
            amount(entry.old).compareTo(amount(saved?.oldOutstandingCollectionTarget)) != 0

    fun pct(achieved: BigDecimal, target: BigDecimal): Int? =
        if (target.signum() <= 0) null else achieved.multiply(BigDecimal(100)).divide(target, 0, RoundingMode.HALF_UP).toInt()

    fun inr(v: BigDecimal): String = MoneyFormat.inr(v.setScale(0, RoundingMode.HALF_UP))
    fun inr(v: String?): String = inr(amount(v))

    /** Short form for tiles and charts: ₹2.5 Cr, ₹25 L, ₹45K, ₹900. */
    fun compact(v: BigDecimal): String {
        val a = v.abs()
        val sign = if (v.signum() < 0) "-" else ""
        fun f(x: BigDecimal): String = x.setScale(if (x < BigDecimal(10)) 1 else 0, RoundingMode.HALF_UP).stripTrailingZeros().toPlainString()
        return sign + when {
            a >= BigDecimal(10_000_000) -> "₹${f(a.divide(BigDecimal(10_000_000)))} Cr"
            a >= BigDecimal(100_000) -> "₹${f(a.divide(BigDecimal(100_000)))} L"
            a >= BigDecimal(1_000) -> "₹${f(a.divide(BigDecimal(1_000)))}K"
            else -> "₹" + a.setScale(0, RoundingMode.HALF_UP).toPlainString()
        }
    }
    fun compact(v: String?): String = compact(amount(v))

    fun ym(year: Int, month: Int) = String.format(Locale.US, "%04d-%02d", year, month)

    /** The month a planned date falls in ("2026-12-05" -> 2026 to 12). */
    fun monthOf(isoDate: String): Pair<Int, Int>? = runCatching {
        isoDate.substring(0, 4).toInt() to isoDate.substring(5, 7).toInt()
    }.getOrNull()
}
