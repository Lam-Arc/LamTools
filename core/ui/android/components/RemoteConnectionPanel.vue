<template>
  <!-- 说明：(桌面设备页使用共享标题、面板与错误反馈)。 -->
  <section class="device-page" :class="{ 'device-page--desktop': isDesktop }" data-remote-connection :data-inline-subpage="embedded && revokeDecision ? 'decision' : embedded && addDeviceOpen ? 'pairing' : embedded && fileTarget ? 'files' : undefined" :data-center-embedded="embedded || undefined">
    <header class="device-page__head" :class="{ 'sunday-page-heading': isDesktop }">
      <div class="device-page__intro">
        <h2 v-if="!hideTitle" class="device-page__title" data-section-heading :class="{ 'sunday-page-title': isDesktop }">{{ t("设备连接") }}</h2>
        <p class="device-page__sub" :class="{ 'sunday-page-description': isDesktop }">
          {{ isDesktop
            ? t("在手机或平板上使用这台电脑。新设备只需配对一次。")
            : t("选择在哪里工作：这台手机，或一台配对过的电脑。") }}
        </p>
      </div>
      <button v-if="!isDesktop" class="device-page__refresh" type="button" :disabled="busy" @click="refresh">
        <RefreshCw :size="14" :stroke-width="2" aria-hidden="true" />
        {{ t("刷新") }}
      </button>
    </header>

    <p v-if="error" :class="isDesktop ? 'sunday-page-status sunday-page-status--error' : 'device-page__error'" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus> <ErrorFeedback v-if="!pendingApproval" area="Device connection" :error="error" /></p>

    <p v-if="reallowNotice" class="device-page__foot" role="status">{{ reallowNotice }}</p>
    <button v-if="pairingRevoked && !addDeviceOpen && !busy" type="button" class="device-page__button" @click="openRevokedDevices">{{ t('查看已撤销的设备') }}</button>
    <template v-if="!isDesktop">
      <div class="device-cards">
        <!-- 说明：(手机无本机出码能力，只保留其真实的切回操作)。 -->
        <DeviceConnectionCard kind="mobile" :local-label="t('本机设备')" :name="localName || t('这台手机')"
          :status="t(activeId === 'local' ? '当前使用' : '正在使用其他设备')" :current="activeId === 'local'">
          <template v-if="activeId !== 'local'" #actions>
            <button class="device-pill" type="button" :disabled="busy" data-device-switch="local"
              @click="switchTo('local')">{{ t('切到本机') }}</button>
          </template>
        </DeviceConnectionCard>

        <section class="device-cards__others" data-other-devices :aria-label="t('其他设备')">
          <div class="device-cards__toolbar">
            <h3>{{ t('其他设备') }}<span v-if="mobileCards.length">{{ mobileCards.length }}</span></h3>
            <button type="button" class="device-page__button home-add-trigger" data-global-add :aria-expanded="addDeviceOpen"
              @click="openAddDevice"><Plus :size="17" aria-hidden="true" />{{ t('添加设备') }}</button>
          </div>
          <div v-if="mobileCards.length" class="device-cards__peers">
            <DeviceConnectionCard v-for="card in mobileCards" :key="card.id"
              :more-label="(card.trusted || card.saved) ? (card.identity ? card.name + ' · ' + card.identity : card.name) + ' · ' + t('更多操作') : undefined"
              :expanded="expandedPeer === card.id" @toggle-more="expandedPeer = expandedPeer === card.id ? '' : card.id" :kind="card.saved ? 'computer' : 'unknown'"
              :name="card.name" :identity="card.identity" :status="deviceCardStatus(card.id)" :available="peer === card.id && usable" :current="activeId === card.id"
              :wallpaper="cardWallpaper?.peer === card.id ? cardWallpaper.src : undefined">
              <template #actions>
                <button class="device-pill" type="button" :disabled="busy" :data-device-files="card.id"
                  @click="openFileManager(card.id)"><FolderUp :size="16" aria-hidden="true" />{{ t('文件传输') }}</button>
                <button v-if="card.saved?.ticket && activateRemoteDesktop" class="device-pill" type="button" :disabled="busy"
                  :data-device-desktop="card.id" @click="openPairedDesktop(card.id)"><MonitorPlay :size="16" aria-hidden="true" />{{ t('远程桌面') }}</button>
              </template>
              <template v-if="card.trusted || card.saved" #more>
                  <div class="device-cards__extra">
                    <button v-if="card.saved && activeId !== card.id" type="button" class="device-pill" :disabled="busy"
                      :data-device-switch="card.id" @click="switchTo(card.id)">{{ t('切换工作设备') }}</button>
                    <button class="device-pill" type="button" :disabled="busy" @click="beginRename(card.id, card.alias || '')">{{ t('设置别名') }}</button>
                    <button class="device-pill device-pill--danger" type="button" :disabled="busy" data-device-revoke
                      @click="confirmRevoke(card.id, card.name)">{{ t('撤销配对') }}</button>
                  </div>
                  <form v-if="renameTarget === card.id" class="device-alias-form" @submit.prevent="saveAlias">
                    <label>{{ t('设备别名') }}<input v-model="renameValue" :placeholder="card.hostname" maxlength="80" data-device-alias-input /></label>
                    <button type="button" class="device-pill" @click="renameTarget = ''">{{ t('取消') }}</button>
                    <button type="submit" class="device-pill" data-device-alias-save>{{ t('保存') }}</button>
                  </form>
              </template>
            </DeviceConnectionCard>
          </div>
          <p v-else-if="!busy" class="device-cards__empty"><SundayStatus kind="empty">{{ t('还没有其他已配对设备') }}</SundayStatus></p>
        </section>
        <p v-if="!addDeviceOpen && busy && progressText" class="device-page__progress" role="status"><SundayStatusMark kind="loading" :size="18" />
          {{ progressText }}（{{ t('已等待 {0} 秒', { 0: elapsed }) }}）
        </p>
      </div>
      <!-- 说明：(只由本机主动添加，不代其他电脑读取、复制或出示配对码)。 -->
      <component :is="embedded ? 'section' : 'dialog'" v-show="!embedded || addDeviceOpen" ref="addDialog" class="sunrise-host" :class="{'is-inline-pairing':embedded}" :aria-label="t('设备配对')" @close="closeAddDevice" @keydown.esc.stop>
        <DevicePairingSheet v-if="addDeviceOpen" v-model="ticketInput" mobile screen="connect"
          :busy="busy || pendingApproval" :error="pendingApproval ? '' : error"
          :status="pendingApproval ? error : busy ? progressText || t('正在打开相机…') : ''"
          @scan="scan" @pair="connect"
          @back="closePairingSurface">
          <button v-if="pairingRevoked && !busy" type="button" data-open-revoked-devices @click="openRevokedDevices">{{ t('查看已撤销的设备') }}</button>
        </DevicePairingSheet>
      </component>

      <!-- 说明：(一个开关，不开就没有通知；
           开了只把进程留在前台，连接本身仍由 Rust 宿主负责)。 -->
      <label class="device-page__toggle">
        <input
          type="checkbox"
          class="sunday-checkbox"
          :checked="keepAlive"
          :disabled="busy"
          data-p2p-keepalive
          @change="onKeepAliveChange"
        />
        <span>{{ t("后台保持连接") }}</span>
      </label>
      <p class="device-page__foot">
        {{ t("开启后会显示一条低优先级通知，减少系统在后台把连接挂起。") }}
      </p>
    </template>

    <!-- 说明：(优先显示唯一的下一步：出码、确认具体设备或查看配对结果)。 -->
    <template v-else>
      <section class="desktop-pairing sunday-page-panel" :aria-label="t('添加设备')" data-desktop-pairing>
        <div class="desktop-pairing__head">
          <h3>{{ pending.length ? t('待确认设备') : desktopDecision?.accepted ? t('配对完成') : t('添加设备') }}</h3>
          <div class="device-page__service" data-p2p-service-status>
            <span v-if="serviceError" class="device-page__service-text" data-p2p-service-error>
              {{ t("暂时无法生成二维码：{0}", { 0: serviceError }) }} <ErrorFeedback area="Device service" :error="serviceError" />
            </span>
            <span v-else-if="desktopLiveCode && !pending.length" class="device-page__expiry">
              {{ persistentPairing ? t("成功配对一次后失效") : t("二维码 {0} 秒后失效", { 0: expiresIn }) }}
            </span>
            <span v-else-if="desktopCodeExpired && !pending.length" class="device-page__expiry">
              {{ t("二维码已过期") }}
            </span>
          </div>
        </div>

        <div v-if="pending.length" data-p2p-pending>
          <p class="desktop-pairing__next" role="status">{{ t("有设备等待确认配对") }}。{{ t("只确认你刚才操作的设备。") }}</p>
          <ul class="device-list">
            <li v-for="item in pending" :key="item.requestId || item.id" class="device-item desktop-pairing__request">
              <span class="device-item__icon"><Smartphone :size="18" :stroke-width="1.9" aria-hidden="true" /></span>
              <span class="device-item__body">
                <span class="device-item__name">{{ item.name || t("新设备") }}</span>
                <span class="device-item__meta" :title="item.id">{{ t("设备标识 {0}", { 0: shortId(item.id) }) }}</span>
              </span>
              <div class="desktop-pairing__buttons">
                <button class="device-page__button is-primary" type="button" :disabled="busy" @click="decideDevice(item, true)">{{ t("确认") }}</button>
                <button class="device-page__button" type="button" :disabled="busy" @click="decideDevice(item, false)">{{ t("拒绝") }}</button>
              </div>
            </li>
          </ul>
        </div>

        <div v-else-if="desktopLiveCode" class="pair-card">
          <div v-if="qrSvg" class="pair-card__qr" v-html="qrSvg" aria-hidden="true"></div>
          <div class="pair-card__side">
            <p class="desktop-pairing__next" role="status">{{ t("用 Sunday M 扫码，再回到这里确认设备。") }}</p>
            <p v-if="qrLoading && !qrSvg" class="pair-card__hint" role="status"><SundayStatus kind="loading">{{ t("正在绘制二维码…") }}</SundayStatus></p>
            <p v-if="qrError" class="sunday-page-status sunday-page-status--error" role="alert" data-p2p-qr-error><SundayStatusMark kind="error" :size="18" />
              {{ t("二维码生成失败。可重试，或使用配对码。") }}
            </p>
            <div class="desktop-pairing__buttons">
              <button class="device-page__button is-primary" type="button" :disabled="busy" data-p2p-copy @click="copyTicket">
                <Copy :size="16" aria-hidden="true" />
                <span aria-live="polite">{{ copied ? t("已复制") : t("复制配对码") }}</span>
              </button>
              <button v-if="qrError" class="device-page__button" type="button" :disabled="busy || qrLoading" data-p2p-qr-retry @click="refreshQr(ticket)">{{ t("重试") }}</button>
              <button class="device-page__link" type="button" :disabled="busy" data-p2p-reissue @click="createTicket({ renew: true })">{{ persistentPairing ? t("作废并换码") : t("重新生成") }}</button>
            </div>
            <details class="desktop-pairing__code" :open="copyError || undefined">
              <summary>{{ t("查看配对码") }}</summary>
              <code class="pair-card__ticket" :title="ticket" data-remote-ticket>{{ ticket }}</code>
            </details>
            <p v-if="copyError" class="sunday-page-status sunday-page-status--error" role="alert"><SundayStatusMark kind="error" :size="18" />{{ t("复制失败，请手动选中配对码。") }}</p>
          </div>
        </div>

        <div v-else class="desktop-pairing__empty">
          <p v-if="desktopDecision" class="desktop-pairing__next" role="status" data-p2p-decision>
            {{ desktopDecision.accepted
              ? usable && peer === desktopDecision.id
                ? t("{0} 已连接。", { 0: desktopDecision.name })
                : t("已确认 {0}，它会自动连接。", { 0: desktopDecision.name })
              : persistentPairing
      ? t("已拒绝 {0}，配对码未使用。", { 0: desktopDecision.name })
      : t("已拒绝 {0}。如果是你的设备，请生成新码。", { 0: desktopDecision.name }) }}
          </p>
          <p v-else class="desktop-pairing__next" role="status">
            {{ pairingSyncPending ? t("正在更新配对码…") : t("打开手机或平板上的 Sunday M，准备扫码。") }}
          </p>
          <button class="device-page__button" :class="{ 'is-primary': !desktopDecision?.accepted }" type="button"
            :disabled="busy || pairingSyncPending" data-p2p-generate @click="createTicket()">
            <QrCode :size="17" :stroke-width="1.8" aria-hidden="true" />
            {{ desktopGenerating
              ? t("正在生成…")
              : persistentPairing && canUseTicket ? t("显示配对码")
              : desktopCodeExpired || serviceError ? t("重新生成二维码") : t("生成配对二维码") }}
          </button>
        </div>

        <button v-if="running" class="device-page__link desktop-pairing__stop" type="button"
          :disabled="busy" data-p2p-stop @click="stopServing">{{ t("停止本次远程访问") }}</button>
      </section>

      <!-- 说明：(view=connected 才说连上；
           降级必须给一句话原因，不能继续显示正常)。 -->
      <div v-if="usable" class="device-page__note" data-p2p-connected>
        <span v-if="!(desktopDecision?.accepted && peer === desktopDecision.id)">{{ t("手机已连上这台电脑。") }}</span>
        <button class="device-page__link" type="button" :disabled="busy" @click="disconnect">{{ t("断开") }}</button>
      </div>
      <div v-else-if="statusHint" class="device-page__note is-degraded" data-p2p-status-hint>
        {{ statusHint }}
        <button v-if="connected" class="device-page__link" type="button" :disabled="busy" @click="disconnect">{{ t("断开") }}</button>
      </div>

      <!-- 说明：
           (主界面只说连上没连上；走直连还是经中继收进可展开的详情)。 -->
      <details v-if="connected" class="device-page__details" data-p2p-path>
        <summary>{{ t("连接详情") }}</summary>
        <dl>
          <div>
            <dt>{{ t("当前设备") }}</dt>
            <dd>{{ currentDeviceName || (peer ? shortId(peer) : "—") }}</dd>
          </div>
          <div>
            <dt>{{ t("连接方式") }}</dt>
            <dd data-p2p-path-value>{{ pathLabel }}</dd>
          </div>
          <div v-if="rttMs > 0">
            <dt>{{ t("延迟") }}</dt>
            <dd data-p2p-rtt>{{ rttMs }} ms</dd>
          </div>
          <div>
            <dt>{{ t("会话") }}</dt>
            <dd>{{ sessionResumed ? t("已恢复") : t("未恢复") }}</dd>
          </div>
        </dl>
      </details>

      <!-- 说明：(在线的每台一行，点切换立即生效；当前那台永远只认宿主给的那一台)。 -->
      <ul v-if="onlineDevices.length > 1" class="device-list" data-p2p-online-devices>
        <li
          v-for="item in onlineDevices"
          :key="item.id"
          class="device-item"
          :class="{ 'is-active': item.current }"
        >
          <span class="device-item__icon"><Smartphone :size="18" :stroke-width="1.9" aria-hidden="true" /></span>
          <span class="device-item__body">
            <span class="device-item__name">{{ item.name || shortId(item.id) }}</span>
            <span class="device-item__meta">
              {{ pathText(item.path) }}
              <template v-if="item.session"> · {{ t("会话已恢复") }}</template>
            </span>
          </span>
          <span v-if="item.current" class="device-item__badge is-here">{{ t("当前") }}</span>
          <button
            v-else
            class="device-item__action"
            type="button"
            :disabled="busy"
            :data-device-current="item.id"
            @click="switchDevice(item.id)"
          >
            {{ t("切换") }}
          </button>
        </li>
      </ul>

      <!-- 说明：(状态通道坏了就摆出来，不让界面继续显示旧状态)。 -->
      <p v-if="protocolError" class="device-page__error" data-p2p-protocol-error>
        {{ t("状态通道异常：{0}", { 0: protocolError }) }} <ErrorFeedback area="Device protocol" :error="protocolError" />
      </p>
      <details class="device-page__details desktop-pairing__advanced" :open="pendingApproval || undefined">
        <summary>{{ t("更多连接选项") }}</summary>
        <button class="device-page__link" type="button" :disabled="busy" @click="refresh">{{ t("刷新状态") }}</button>
        <label class="device-page__toggle">
          <input type="checkbox" class="sunday-checkbox" :checked="autoConnect"
            :disabled="busy || savingAutoConnect" data-p2p-autoconnect @change="onAutoConnectChange" />
          <span>{{ t("启动时自动开启远程访问") }}</span>
        </label>
        <details class="device-page__paste" :open="pendingApproval || undefined">
          <summary>{{ t("配对另一台 Sunday 电脑") }}</summary>
          <textarea v-model="ticketInput" rows="2" spellcheck="false" :aria-label="t('配对长码')" placeholder="sunday3:…" />
          <button class="device-page__button" type="button" :disabled="busy || pendingApproval || !ticketInput.trim()" @click="connect">
            {{ t("配对") }}
          </button>
          <p v-if="desktopPairingMessage" role="status">{{ desktopPairingMessage }}</p>
        </details>
      </details>
    </template>

    <details v-if="revoked.length || (isDesktop && devices.length)" ref="revokedDetails" data-revoked-devices class="device-page__trusted">
      <summary>{{ t(isDesktop ? '已配对设备' : '已撤销的设备') }} <span>{{ isDesktop ? devices.length : revoked.length }}</span></summary>
      <ul v-if="isDesktop">
        <li v-for="device in devices" :key="device.id">
          <span :title="device.id">{{ device.name || shortId(device.id) }}</span>
          <button type="button" :disabled="busy" @click="confirmRevoke(device.id, device.name || shortId(device.id))">{{ t('撤销配对') }}</button>
        </li>
      </ul>
      <!-- 说明：(撤销之后那台设备不该还能连；这里把被撤销的列出来，可以重新允许) -->
      <p v-if="revoked.length" class="device-page__foot">{{ t('如需再次连接，请对相应设备点击「重新允许」，然后使用新的配对码。重新允许不会自动授予配对权限。') }}</p>
      <ul v-if="revoked.length">
        <li v-for="device in revoked" :key="device.id">
          <span :title="device.id">{{ device.name || shortId(device.id) }} · {{ t("已撤销") }}</span>
          <button type="button" :disabled="busy" :data-device-allow="device.id" @click="allow(device.id)">{{ t("重新允许") }}</button>
        </li>
      </ul>
    </details>

    <!-- 说明：
         (设备页是互传的落脚点：正在传的、传完的、收到过的都在同一块里，不用去别处找)。 -->
    <DeviceFileTransfer ref="filePanel" :embedded="embedded" v-if="fileTarget && host()" :key="fileTarget.id"
      :peer="fileTarget.id" :name="fileTarget.name" :invoke="host()!"
      :connect="connectFileTarget" @close="closeFileManager" />
    <TransferPanel
      v-if="isDesktop || isMobileTransfer"
      :mobile="isMobileTransfer"
      :invoke="host() ?? undefined"
      :preview-services="services ? transferPreview : undefined"
      @retry="onTransferRetry"
    />

    <SundayAppDialog :open="!!revokeDecision" :embedded="embedded" :show-actions="true" danger
      :title="t('撤销配对')" :detail="revokeDecision ? t('解除与 {0} 的配对后，需要重新配对才能连接。', { 0: revokeDecision.name }) : ''"
      :confirm-label="t('撤销配对')" @cancel="revokeDecision = null" @confirm="acceptRevoke" />
  </section>
</template>

<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import { t } from '@/i18n/index.ts'

import { computed, inject, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { Copy, FolderUp, MonitorPlay, Plus, QrCode, RefreshCw, Smartphone } from 'lucide-vue-next'
import type { RemoteConnectionServices } from '@/components/remoteConnectionServices.ts'
import TransferPanel from '@/components/TransferPanel.vue'
import DeviceFileTransfer from '@/file-library/DeviceFileTransfer.vue'
import { readWallpaperThumbnail } from '@/app/remoteWallpaper'
import SundayAppDialog from '@/components/SundayAppDialog.vue'
import DevicePairingSheet from '@/components/DevicePairingSheet.vue'
import DeviceConnectionCard from '@/components/DeviceConnectionCard.vue'
import { pairedDeviceDesktopAction } from '@/core-app/deviceDesktopAction'

import {
  activateDevice,
  mergeRuntimeDevices, readDeviceAliases, renameDeviceAlias, switchRuntimeDevice, removeRuntimeDevice,
  ensureRemote,
  readDevices,
  readKeepAlivePref,
  readTicket,
  rememberDevice,
  saveConnectedDevice,
  saveKeepAlivePref,
  saveTicket,
  type PairedDevice,
} from '@/app/remoteSession.ts'
import { explainStatus, isAwaitingApproval, isUsable } from '@/app/remoteReconnect.ts'

/**
 * 设备连接页。
 *
 * 说明：“设备连接页面你也要重做一遍，
 * 现在的样式太普通了，不易用”+(所以这一页的主体是设备清单：本机一行、每台配对过的
 * 电脑一行，行内直接切换；扫码与粘贴退到清单下面当“添加设备”，不再是首屏唯一动作)。
 *
 * 命令由宿主提供：桌面是 p2p_ticket / p2p_qr / …，手机是 p2p_scan / p2p_connect / …。
 * 这里只做界面，协议与身份都在 core/p2p。
 */
const props = defineProps<{
  platform?: 'desktop' | 'mobile' | 'web'
  services?: RemoteConnectionServices
  hideTitle?: boolean
  embedded?: boolean
  pairOnOpen?: boolean
}>()
// 说明：(设备页展厅的传输区不订阅真实位置或文件事件)。
const transferPreview = { open: () => undefined }

const ticket = ref('')
const qrSvg = ref('')
const qrError = ref(false)
const qrLoading = ref(false)
const copyError = ref(false)
const pairingSyncPending = ref(false)
const ticketInput = ref('')
const serving = ref(false)
/** 传输进程是否真的在跑（p2p_status 的 running）。 */
const running = ref(false)
/** 启动失败原因（进程找不到、端口被占之类），空表示没问题。 */
const serviceError = ref('')
/** 当前二维码的过期时间（Unix 秒），0 表示没有可用的码。 */
const expiresAt = ref(0)
const persistentPairing = ref(false)
/** 每秒走一格，用来把过期时间显示成倒计时。 */
const clock = ref(Math.floor(Date.now() / 1000))
const expiresIn = computed(() => (expiresAt.value > 0 ? Math.max(0, expiresAt.value - clock.value) : 0))
const canUseTicket = computed(() => !pairingSyncPending.value && Boolean(ticket.value) && (persistentPairing.value || expiresIn.value > 0))
const connected = ref(false)
/** 宿主给的分层结论（view/reason/layers）；旧宿主没有这些字段时退回 connected。 */
const view = ref('')
const reason = ref('')
/** 「启动时自动开启远程访问」开关（宿主持久化在 p2p-prefs.json）。 */
const autoConnect = ref(false)
const savingAutoConnect = ref(false)
const peer = ref('')
/** 当前连接走的是直连还是中继（宿主给的 path；空/unknown 表示还在判定）。 */
const pathKind = ref('unknown')
/** 当前选中路径的往返延迟（毫秒）；0 表示还没测出来。 */
const rttMs = ref(0)
/** 当前设备的显示名（多设备时用来分清是哪一台）。 */
const currentDeviceName = ref('')
/** 当前那台的会话是否真的恢复过（宿主按「当前设备」给，不按「有设备」猜）。 */
const sessionResumed = ref(false)
/** 已连上的设备清单（宿主的 devices）：多设备时点这里切换。 */
const onlineDevices = ref<Array<{ id: string; name: string; path: string; session: boolean; current: boolean }>>([])
/** 状态通道解析失败的原因：非空就说明传输进程与宿主的契约坏了。 */
const protocolError = ref('')
const devices = ref<Array<{ id: string; name: string }>>([])
const revoked = ref<Array<{ id: string; name: string }>>([])
/** 已经扫码、但还在等电脑确认的设备（宿主从 p2p-pairing.json 读出来）。 */
type PendingPairingDevice = { id: string; name: string; requestedAt?: number; expiresAt?: number; requestId?: string }
const pending = ref<PendingPairingDevice[]>([])
/** 手机扫了码，但电脑还没确认：界面靠它自动重试。 */
const pendingApproval = ref(false)
/** 手机：后台保持连接（前台服务）；桌面不显示这个开关。 */
const keepAlive = ref(true)
let approvalTimer: number | null = null
let approvalAttempts = 0
let pairingSession = 0
let activePairAttempt: string | undefined
let pairingBusy = false
const paired = ref<PairedDevice[]>([])
const activateRemoteDesktop = inject(pairedDeviceDesktopAction, undefined)
const localName = ref('')
const addDeviceOpen = ref(false)
const revokedDetails = ref<HTMLDetailsElement>()
const pairingRevoked = computed(() => !isDesktop.value && error.value.includes('这台电脑的配对已撤销'))
const reallowNotice = ref('')
async function openRevokedDevices() {
  if (busy.value) return
  closePairingSurface()
  ticketInput.value = ''
  await refresh()
  await nextTick()
  if (revokedDetails.value) {
    revokedDetails.value.open = true
    revokedDetails.value.scrollIntoView({ block: 'nearest' })
    revokedDetails.value.querySelector<HTMLElement>('summary')?.focus({ preventScroll: true })
  } else if (!error.value) {
    error.value = t('未读取到已撤销的设备，请刷新设备列表后重试。')
  }
}
const addDialog = ref<HTMLDialogElement>()
const expandedPeer = ref('')
async function openAddDevice() {
  const dialog = addDialog.value
  if (!dialog || (props.embedded ? addDeviceOpen.value : dialog.open)) return
  if (!props.embedded && addDeviceOpen.value) closeAddDevice() // A previous close event may still be queued.
  if (!pendingApproval.value && !busy.value) error.value = ''
  addDeviceOpen.value = true
  await nextTick()
  if (mounted && !props.embedded && !dialog.open) dialog.showModal()
}
function closeAddDevice() {
  if (!props.embedded && addDialog.value?.open) return
  addDeviceOpen.value = false
  if (pendingApproval.value) error.value = ''
  stopApprovalWait()
  ticketInput.value = ''
}
function closePairingSurface(){if(props.embedded)closeAddDevice();else addDialog.value?.close()}
function goBack(){if(revokeDecision.value){revokeDecision.value=null;return true}if(addDeviceOpen.value){closePairingSurface();return true}if(fileTarget.value){if(filePanel.value)filePanel.value.navigateBack();else closeFileManager();return true}return false}
defineExpose({goBack})
function onPairingBack(event: Event) {
  const top = addDialog.value
  if (props.embedded || !top?.open) return
  event.preventDefault()
  event.stopImmediatePropagation()
  top.close()
}
const aliases = ref(readDeviceAliases())
const mobileCards = computed(() => mergeRuntimeDevices(devices.value, revoked.value, paired.value, aliases.value))
const renameTarget = ref('')
const renameValue = ref('')
function beginRename(id: string, current: string) { renameTarget.value = id; renameValue.value = current }
function saveAlias() {
  try {
    renameDeviceAlias(renameTarget.value, renameValue.value)
    aliases.value = readDeviceAliases()
    renameTarget.value = ''
  } catch (cause) { error.value = String(cause) }
}
function deviceCardStatus(id: string) {
  if (peer.value === id && usable.value) return t(activeId.value === id ? '已配对 · 当前使用' : '已配对 · 已连接')
  return activeId.value === id ? t('当前使用 · 离线') : t('已配对')
}
function openPairedDesktop(id: string) {
  const device = mobileCards.value.find(card => card.id === id)?.saved
  if (device && activateRemoteDesktop) activateRemoteDesktop(device)
  else error.value = t('这台设备没有可用的远程桌面连接记录。')
}
const revokeDecision = ref<{ id:string; name:string } | null>(null)
function confirmRevoke(id: string, name: string) {
  if (busy.value || revokeDecision.value || !(isDesktop.value ? devices.value : mobileCards.value).some(device => device.id === id)) return
  revokeDecision.value = { id, name }
}
function acceptRevoke() {
  const target = revokeDecision.value
  revokeDecision.value = null
  if (!target || busy.value || !(isDesktop.value ? devices.value : mobileCards.value).some(device => device.id === target.id)) return
  void revoke(target.id)
}
const busy = ref(false)
const error = ref('')
const desktopPairingMessage = ref('')
const desktopGenerating = ref(false)
const desktopShowCode = ref(false)
const desktopDecision = ref<{ accepted: boolean; id: string; name: string } | null>(null)
const desktopResolvedTicket = ref('')
const pairingFocused = ref(false)
let autoPairAttempted = false
const desktopLiveCode = computed(() =>
  desktopShowCode.value && canUseTicket.value && ticket.value !== desktopResolvedTicket.value
  && (!props.pairOnOpen || pairingFocused.value),
)
const desktopCodeExpired = computed(() =>
  desktopShowCode.value && Boolean(ticket.value) && ticket.value !== desktopResolvedTicket.value && !pairingSyncPending.value && !persistentPairing.value && expiresIn.value === 0,
)
const copied = ref(false)
let copyTimer: number | undefined
let pairingRevision = 0
let syncedPairingCodeRevision: number | undefined
let requestedPairingCodeRevision: number | undefined
let autoConnectRevision = 0
const elapsed = ref(0)
const progressText = ref('')
let progressTimer: number | null = null

const isDesktop = computed(() => (props.platform ?? 'desktop') === 'desktop')
const isMobileTransfer = computed(() => props.platform === 'mobile' && !props.services && Boolean(host()))
const filePanel=ref<InstanceType<typeof DeviceFileTransfer>>()
const fileTarget = ref<{ id: string; name: string }>()
let fileOpener: HTMLElement | null = null

function openFileManager(id: string) {
  const card = mobileCards.value.find(item => item.id === id)
  if (busy.value || fileTarget.value || !card || !host()) return
  // Choosing a direction does not connect, choose a file, or change the workbench.
  fileOpener = document.activeElement instanceof HTMLElement ? document.activeElement : null
  fileTarget.value = { id, name: card.name }
}

async function connectFileTarget(signal: AbortSignal) {
  const id = fileTarget.value?.id
  if (!id || signal.aborted || !mobileCards.value.some(item => item.id === id)) {
    throw new Error(t('这台设备已不在可传输的设备列表中。'))
  }
  // Never silently change the selected work device or reuse a different peer's link.
  if (activeId.value !== 'local' && activeId.value !== id && peer.value !== id) {
    throw new Error(t('正在使用另一台设备，请连接这张卡片对应的设备后再传输文件。'))
  }
  const status = await call<HostStatus>('p2p_status')
  signal.throwIfAborted()
  if (status?.peer === id && isUsable(status)) return
  if (status?.peer && status.peer !== id && status.connected) {
    throw new Error(t('正在连接另一台设备。请先连接这张卡片对应的设备。'))
  }
  if (await ensureRemote(7000, id, signal) !== id || fileTarget.value?.id !== id) {
    throw new Error(t('暂时无法连接这台设备。请确认它在线，然后重试。'))
  }
}

function closeFileManager() {
  fileTarget.value = undefined
  const opener = fileOpener
  fileOpener = null
  // The native modal must close before restoring focus to the underlying card.
  void nextTick(() => opener?.focus())
}

/**
 * 说明：(view==='connected' 才算可用；
 * degraded / connecting / offline 一律不算，哪怕隧道还活着)。
 */
// 空字符串表示「这个宿主没给 view」（旧宿主），必须传 undefined 才会回退到 connected。
const usable = computed(() => isUsable({ view: view.value || undefined, reason: reason.value, connected: connected.value }))
/**
 * 不可用时的一句话原因。
 *
 * 说明：(只有「本来连着、现在不成立」才提示；
 * 桌面还没等到手机连的时候不该冒一句「还没有连接到电脑」)。
 */
const statusHint = computed(() => {
  if (usable.value) return ''
  if (!connected.value && view.value !== 'degraded') return ''
  return explainStatus({ view: view.value || undefined, reason: reason.value, connected: connected.value })
})
/** 当前在哪一台设备上工作：连着电脑就是对端 id，否则本机。 */
/**
 * 界面此刻真正在用的工作环境（不是隧道状态）。
 *
 * 说明：(以前这里用 connected && peer 推断，隧道一连上就
 * 认为当前是电脑，可界面走的是启动时选定的通道，两者能同时成立又互相矛盾)。
 * 启动流程会把实际选择写进 localStorage，这里照它显示。
 */
/** 只读一次 localStorage 不够：切换之后到重载之间，徽标要立刻跟着走。 */
function readActive(): string {
  if (props.services) return 'local'
  try {
    return localStorage.getItem('sunday.p2p.active') || 'local'
  } catch {
    return 'local'
  }
}

const activeId = ref(readActive())

/** 点整行就能切，不用先找到右边那颗按钮。 */
function host(): ((command: string, args?: Record<string, unknown>) => Promise<unknown>) | null {
  // 说明：(隔离预览不连接或修改实际桌面设备)。
  if (props.services) return props.services.invoke
  const bridge = (window as unknown as {
    __TAURI_INTERNALS__?: { invoke: (command: string, args?: Record<string, unknown>) => Promise<unknown> }
  }).__TAURI_INTERNALS__
  return bridge ? bridge.invoke.bind(bridge) : null
}

async function call<T>(command: string, args?: Record<string, unknown>): Promise<T | null> {
  const invoke = host()
  if (!invoke) return null
  return (await invoke(command, args)) as T
}

function shortId(id: string): string {
  return id.length > 12 ? `${id.slice(0, 6)}…${id.slice(-4)}` : id
}

// 说明：(重试原传输，始终交给宿主查找原接收设备)。
async function onTransferRetry(payload: { id: string }): Promise<void> {
  const invoke = host()
  if (!invoke) return
  busy.value = true
  error.value = ''
  try {
    await invoke('p2p_retry_transfer', { id: payload.id })
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

function loadPaired(): void {
  paired.value = props.services ? [] : readDevices()
  aliases.value = readDeviceAliases()
}

interface HostStatus {
  running?: boolean
  serving?: boolean
  connected?: boolean
  peer?: string | null
  ticket?: string
  localDeviceName?: string
  expiresAt?: number
  pairingCodeRevision?: number
  persistentPairing?: boolean
  error?: string | null
  binaryError?: string | null
  view?: string
  reason?: string
  autoConnect?: boolean
}

function applyStatus(status: HostStatus, pairingIsCurrent = true, preferenceIsCurrent = true): void {
  if (typeof status.localDeviceName === 'string' && status.localDeviceName.trim()) localName.value = status.localDeviceName.trim()
  if (typeof status.running === 'boolean' || typeof status.serving === 'boolean') {
    running.value = status.running === true || status.serving === true
    serving.value = status.serving ?? running.value
  }
  if ('error' in status || 'binaryError' in status) serviceError.value = status.error || status.binaryError || ''
  if (typeof status.connected === 'boolean') connected.value = status.connected
  if (status.peer === null || typeof status.peer === 'string') peer.value = status.peer ?? ''
  if (typeof status.view === 'string') view.value = status.view
  if (typeof status.reason === 'string') reason.value = status.reason
  if (preferenceIsCurrent && !savingAutoConnect.value && typeof status.autoConnect === 'boolean') {
    autoConnect.value = status.autoConnect
  }
  if (pairingIsCurrent && typeof status.ticket === 'string') {
    setPairingCode(status.ticket, status.expiresAt ?? 0, status.pairingCodeRevision, status.persistentPairing === true)
  } else if (pairingIsCurrent && ticket.value && typeof status.expiresAt === 'number' &&
      (status.pairingCodeRevision === undefined || status.pairingCodeRevision === syncedPairingCodeRevision)) {
    setPairingCode(ticket.value, status.expiresAt, status.pairingCodeRevision, status.persistentPairing ?? persistentPairing.value)
  }
  applyLive(status)
}

async function readStatus(): Promise<void> {
  const revision = pairingRevision
  const preferenceRevision = autoConnectRevision
  const status = await call<HostStatus>('p2p_status')
  if (!status || !mounted) return
  applyStatus(status, revision === pairingRevision, preferenceRevision === autoConnectRevision)
}

function onStatusPush(status: HostStatus): void {
  if (isDesktop.value && status.running === false) {
    setPairingCode('', 0, status.pairingCodeRevision)
  }
  applyStatus(status)
  const revision = status.pairingCodeRevision
  if (!isDesktop.value || revision === undefined || revision === syncedPairingCodeRevision || revision === requestedPairingCodeRevision) return
  requestedPairingCodeRevision = revision
  pairingSyncPending.value = true
  pairingRevision++
  void readStatus().catch(() => {
    // 下次收到状态或手动刷新时可以重试；旧码保持隐藏。
  }).finally(() => {
    if (requestedPairingCodeRevision === revision) requestedPairingCodeRevision = undefined
  })
}

async function refresh(): Promise<void> {
  busy.value = true
  error.value = ''
  activeId.value = readActive()
  try {
    await readStatus()
    loadPaired()
    const list = await call<{ devices?: Array<{ id: string; name: string }>; revoked?: Array<{ id: string; name: string }> }>('p2p_devices')
    devices.value = list?.devices ?? []
    revoked.value = list?.revoked ?? []
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

/**
 * 静默轮询连接状态。
 *
 * 说明：“我根本不知道卡在哪里了”+(手机连上或者断开，
 * 电脑这边应当自己变，而不是让用户盯着二维码猜；断开之后也还留着上一台的残影)。
 */
async function refreshQuiet(force = false): Promise<void> {
  // 说明：(出票据后允许在忙碌状态内刷新有效期，普通轮询仍避开操作)。
  if (busy.value && !force) return
  try {
    await readStatus()
    loadPaired()
  } catch {
    // 轮询失败不打断用户正在做的事。
  }
}

// 说明：(配对码和过期时间一起更新，旧图片和复制反馈随旧码清掉)。
function setPairingCode(value: string, expiry: number, revision?: number, permanent = false): void {
  const changed = value !== ticket.value
  if (changed || expiry !== expiresAt.value || permanent !== persistentPairing.value) pairingRevision++
  syncedPairingCodeRevision = revision
  pairingSyncPending.value = false
  ticket.value = value
  expiresAt.value = expiry
  persistentPairing.value = !!value && permanent
  clock.value = Math.floor(Date.now() / 1000)
  ensureClock()
  if (!changed) return
  qrSvg.value = ''
  qrError.value = false
  copyError.value = false
  copied.value = false
  window.clearTimeout(copyTimer)
  qrLoading.value = false
  if (canUseTicket.value && (!isDesktop.value || desktopShowCode.value)) void refreshQr(value)
}

async function refreshQr(value: string): Promise<void> {
  if (!canUseTicket.value || qrLoading.value || (props.pairOnOpen && !isPairingForeground())) return
  qrLoading.value = true
  try {
    const result = await call<{ svg?: string }>('p2p_qr', { ticket: value })
    if (value !== ticket.value) return
    qrSvg.value = result?.svg?.trim() ?? ''
    qrError.value = !qrSvg.value
  } catch {
    if (value === ticket.value) qrError.value = true
  } finally {
    if (value === ticket.value) qrLoading.value = false
  }
}

async function copyTicket(): Promise<void> {
  if (!desktopLiveCode.value || pending.value.length || (!persistentPairing.value && expiresAt.value <= Math.floor(Date.now() / 1000))
      || (props.pairOnOpen && !isPairingForeground())) return
  const value = ticket.value
  copyError.value = false
  copied.value = false
  window.clearTimeout(copyTimer)
  try {
    if (props.services) await props.services.copy(value)
    else await navigator.clipboard.writeText(value)
    if (value !== ticket.value) return
    copied.value = true
    window.clearTimeout(copyTimer)
    copyTimer = window.setTimeout(() => { copied.value = false }, 1500)
  } catch {
    if (value === ticket.value) copyError.value = true
  }
}

/** 从票据里取出直连地址与中继，用于说明这次会先试什么。 */
function describeTicket(value: string): { ip: string; relay: boolean } {
  try {
    const body = value.trim().replace(/^sunday1:/, '')
    const padded = body.replace(/-/g, '+').replace(/_/g, '/')
      + '='.repeat((4 - (body.length % 4)) % 4)
    const parsed = JSON.parse(atob(padded)) as { addrs?: Array<{ Ip?: string; Relay?: string }> }
    return {
      ip: parsed.addrs?.find((item) => typeof item.Ip === 'string')?.Ip ?? '',
      relay: Boolean(parsed.addrs?.some((item) => typeof item.Relay === 'string')),
    }
  } catch {
    return { ip: '', relay: false }
  }
}

/** 说明：(连接期间说明先试哪条路，并显示已等待时间)。 */
function startConnecting(value: string): void {
  const { ip, relay } = describeTicket(value)
  progressText.value = ip && relay
    ? t('正在连接：先试直连 {0}，失败自动走中继', { 0: ip })
    : ip
      ? t('正在直连 {0}', { 0: ip })
      : t('正在通过中继连接')
  elapsed.value = 0
  if (progressTimer !== null) window.clearInterval(progressTimer)
  progressTimer = window.setInterval(() => {
    elapsed.value += 1
  }, 1000)
}

function stopConnecting(): void {
  if (progressTimer !== null) {
    window.clearInterval(progressTimer)
    progressTimer = null
  }
  progressText.value = ''
  elapsed.value = 0
}

/** 切换工作设备：先断掉现有隧道，再按新选择重开界面。 */
async function switchTo(id: string): Promise<void> {
  if (busy.value || id === activeId.value) return
  stopApprovalWait()
  busy.value = true
  error.value = ''
  try {
    if (props.services) return
    await switchRuntimeDevice(id)
    window.location.reload()
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

/**
 * 说明：(桌面这边勾上就落盘，
 * 下次启动 Core 就绪后自动恢复传输；取消勾选等于下次不自动起)。
 */
function onAutoConnectChange(event: Event): void {
  const target = event.target as HTMLInputElement | null
  void toggleAutoConnect(target ? target.checked : !autoConnect.value)
}

async function toggleAutoConnect(next: boolean): Promise<void> {
  autoConnectRevision++
  savingAutoConnect.value = true
  autoConnect.value = next
  try {
    // Tauri 的命令参数按 camelCase 绑定到 Rust 的 snake_case 参数。
    const result = await call<{ autoConnect?: boolean }>('p2p_config_set', { autoConnect: next })
    if (result && typeof result.autoConnect === 'boolean') autoConnect.value = result.autoConnect
  } catch (cause) {
    // 写盘失败就退回原来的值：界面不能显示一个宿主根本没记住的开关。
    autoConnect.value = !next
    error.value = String(cause)
  } finally {
    savingAutoConnect.value = false
    autoConnectRevision++
  }
}

/** 生成票据即开始接受连接，不再让用户点第二次。 */
async function createTicket({ foregroundOnly = false, renew = false } = {}): Promise<void> {
  if (busy.value || (foregroundOnly && !isPairingForeground())) return
  busy.value = true
  desktopGenerating.value = isDesktop.value
  desktopDecision.value = null
  error.value = ''
  try {
    const args: Record<string, unknown> = {}
    if (isDesktop.value) {
      const apiBase = await call<string>('get_api_base')
      if (!apiBase) throw new Error(t('拿不到本地后端地址'))
      args.apiBase = apiBase
    }
    if (foregroundOnly && (!mounted || !isPairingForeground() || pending.value.length)) return
    const result = await call<HostStatus>('p2p_ticket', { ...args, renew: renew || (Boolean(ticket.value) && !canUseTicket.value) })
    if (!mounted) return
    if (!result?.ticket) throw new Error(t('没有收到配对码，请重试。'))
    desktopShowCode.value = isDesktop.value
    serving.value = true
    running.value = true
    serviceError.value = ''
    setPairingCode(result.ticket, result.expiresAt ?? 0, result.pairingCodeRevision, result.persistentPairing === true)
    await refreshQuiet(true)
    if (desktopLiveCode.value && !qrSvg.value && !qrError.value) void refreshQr(ticket.value)
  } catch (cause) {
    error.value = String(cause)
  } finally {
    desktopGenerating.value = false
    busy.value = false
  }
}

async function stopServing(): Promise<void> {
  busy.value = true
  error.value = ''
  try {
    await call('p2p_serve_stop')
    desktopDecision.value = null
    desktopShowCode.value = false
    desktopResolvedTicket.value = ''
    serving.value = false
    running.value = false
    setPairingCode('', 0)
    await refreshQuiet(true)
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

/** 扫码成功就直接连，不再让用户点“连接”。 */
async function scan(): Promise<void> {
  const session = pairingSession
  pairingBusy = busy.value = true
  error.value = ''
  try {
    const result = await call<{ ticket?: string | null }>('p2p_scan')
    if (!mounted || session !== pairingSession || !(props.embedded ? addDeviceOpen.value : addDialog.value?.open) || !result?.ticket) return
    if (!/^sunday[23]:\S+$/i.test(result.ticket.trim())) {
      error.value = t('请输入电脑上显示的完整配对码。')
      return
    }
    ticketInput.value = result.ticket.trim()
    await connect()
  } catch (cause) {
    if (session === pairingSession) error.value = String(cause)
  } finally {
    if (session === pairingSession) pairingBusy = busy.value = false
  }
}

/** 开关只表达开/停：有票据且用户没关掉时才启动前台服务。 */
async function syncConnectionService(): Promise<void> {
  if (isDesktop.value) return
  const enabled = keepAlive.value && Boolean(readTicket())
  try {
    await call('connection_service_set', { enabled })
  } catch {
    // 老宿主没有这个命令：连接照常可用，只是没有后台保活。
  }
}

function onKeepAliveChange(event: Event): void {
  const target = event.target as HTMLInputElement | null
  keepAlive.value = Boolean(target?.checked)
  saveKeepAlivePref(keepAlive.value)
  void syncConnectionService()
}

async function connect(): Promise<void> {
  const invitation = ticketInput.value.trim()
  if (!isDesktop.value && (!(props.embedded ? addDeviceOpen.value : addDialog.value?.open) || !/^sunday[23]:\S+$/i.test(invitation))) return
  const session = pairingSession
  pairingBusy = busy.value = true
  error.value = ''
  desktopPairingMessage.value = ''
  startConnecting(ticketInput.value)
  try {
    const result = await requestPairing(invitation)
    if (!pairingCurrent(session)) return
    if (isDesktop.value) {
      if (result?.peer) finishDesktopPairing(result)
      return
    }
    if (!result?.peer) throw new Error(t('没能确认这台电脑。请返回设备列表重试。'))
    connected.value = true
    peer.value = result.peer
    // user:“配对成功后建立持久设备信任，下次自动连接”+(保存经当前申请确认的地址。)
    saveConnectedDevice(invitation, result.resume ?? '', result.name || shortId(result.peer))
    void syncConnectionService()
    loadPaired()
    window.location.reload()
  } catch (cause) {
    if (!pairingCurrent(session)) return
    const message = String(cause)
    // 说明：(扫码后只是提出申请；明确告诉用户
    // 去电脑上点确认，而不是把「还没确认」说成连接失败)。
    if (isAwaitingApproval(message)) {
      pendingApproval.value = true
      error.value = t('等待电脑确认：请在电脑的「设备连接」页点「确认」，确认后会自动连上。')
      startApprovalWait(invitation, session)
    } else {
      const detail = message.replace(/^Error:\s*/, '')
      error.value = message.includes('这台电脑的配对已撤销') ? detail + (/。$/.test(detail) ? '' : '。') + t('请先到已撤销的设备列表，点击相应设备的「重新允许」，再使用新配对码。') : message
    }
  } finally {
    if (session === pairingSession) {
      pairingBusy = busy.value = false
      stopConnecting()
    }
  }
}

function pairingCurrent(session: number) {
  return mounted && session === pairingSession && (isDesktop.value || (props.embedded ? addDeviceOpen.value : addDialog.value?.open))
}

function cancelActivePairAttempt() {
  const attempt = activePairAttempt
  activePairAttempt = undefined
  if (attempt) void call('p2p_cancel_connect_attempt', { connectAttempt: attempt }).catch(() => {})
}

async function requestPairing(ticket: string) {
  if (isDesktop.value) return call<{ peer?: string; name?: string; resume?: string }>('p2p_pair_desktop', { ticket })
  // Only this visible user-initiated add-device action grants explicit pairing intent.
  // Native awaits the authenticated Welcome; old hosts may still request retry.
  const attempt = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
  activePairAttempt = attempt
  try {
    const result = await call<{ peer?: string; name?: string; resume?: string }>('p2p_connect', {
      ticket, name: 'Phone', pairingIntent: true, pairingAttempt: attempt, timeoutMs: 120_000,
    })
    if (activePairAttempt !== attempt) throw new Error('已取消设备连接。')
    return result
  } finally {
    if (activePairAttempt === attempt) activePairAttempt = undefined
  }
}

function finishDesktopPairing(result: { peer?: string; name?: string; resume?: string }): void {
  if (!result.peer || !result.resume) return
  const name = result.name || shortId(result.peer)
  rememberDevice(result.resume, name)
  loadPaired()
  ticketInput.value = ''
  error.value = ''
  desktopPairingMessage.value = t('已配对 {0}，可从远程桌面的设备列表连接。', { 0: name })
}

/** user:“电脑显示待确认设备，用户确认配对”+(每 2.5 秒用同一张票重试，确认后自动接上)。 */
function startApprovalWait(ticket: string, session: number): void {
  if (approvalTimer !== null || !ticket) return
  const deadline = Date.now() + 60 * 2_500
  const tick = async () => {
    if (!pairingCurrent(session)) return
    approvalTimer = null
    approvalAttempts += 1
    if (!pendingApproval.value || approvalAttempts > 60 || Date.now() > deadline) {
      if (pendingApproval.value) {
        pendingApproval.value = false
        error.value = t('等待确认超时，请重新配对。')
      }
      stopApprovalWait()
      return
    }
    try {
      const result = await requestPairing(ticket)
      if (!pairingCurrent(session)) return
      if (result?.peer) {
        if (isDesktop.value) {
          pendingApproval.value = false
          stopApprovalWait()
          finishDesktopPairing(result)
          return
        }
        saveConnectedDevice(ticket, result.resume ?? '', result.name || shortId(result.peer))
        void syncConnectionService()
        pendingApproval.value = false
        stopApprovalWait()
        window.location.reload()
        return
      }
    } catch (cause) {
      if (!pairingCurrent(session)) return
      if (!isAwaitingApproval(String(cause))) {
        pendingApproval.value = false
        error.value = String(cause)
        stopApprovalWait()
        return
      }
    }
    approvalTimer = window.setTimeout(tick, 2_500)
  }
  approvalTimer = window.setTimeout(tick, 2_500)
}

function stopApprovalWait(): void {
  pairingSession++
  pendingApproval.value = false
  if (pairingBusy) {
    pairingBusy = busy.value = false
    stopConnecting()
  }
  if (activePairAttempt) {
    cancelActivePairAttempt()
  }
  if (approvalTimer !== null) {
    window.clearTimeout(approvalTimer)
    approvalTimer = null
  }
  approvalAttempts = 0
}

async function disconnect(): Promise<void> {
  stopApprovalWait()
  pendingApproval.value = false
  busy.value = true
  try {
    await call('p2p_disconnect')
    connected.value = false
    peer.value = ''
    // 说明：(隔离预览断开时不修改真实票据，也不重载应用)。
    if (!props.services) {
      saveTicket('')
      void syncConnectionService()
      window.location.reload()
    }
  } finally {
    busy.value = false
  }
}

async function allow(id: string): Promise<void> {
  busy.value = true
  try {
    await call('p2p_allow', { id })
    await refresh()
    if (!isDesktop.value && !revoked.value.some(device => device.id === id)) reallowNotice.value = t('已重新允许该设备。请使用新的配对码添加设备。')
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

async function revoke(id: string): Promise<void> {
  stopApprovalWait()
  busy.value = true
  try {
    if (!isDesktop.value && !props.services) {
      if (await removeRuntimeDevice(id, activeId.value)) { window.location.reload(); return }
    } else await call('p2p_revoke', { id })
    await refresh()
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

/** 保留一个显式信任动作；仅在宿主确认成功后才从待处理移走并作废本页显示的旧码。 */
async function decideDevice(item: PendingPairingDevice, accepted: boolean): Promise<void> {
  const { id, requestId } = item
  if (busy.value || !pending.value.some(device => device.id === id && device.requestId === requestId)) return
  if (persistentPairing.value && !requestId) {
    error.value = t('无法处理这条配对申请，请刷新后重试。')
    return
  }
  const resolvingTicket = ticket.value
  busy.value = true
  error.value = ''
  try {
    const result = await call<{ ok?: boolean }>(accepted ? 'p2p_confirm_device' : 'p2p_reject_device', requestId ? { id, requestId } : { id })
    if (!result || result.ok === false) throw new Error(t('无法处理这条配对申请，请刷新后重试。'))
    desktopResolvedTicket.value = accepted || !persistentPairing.value ? resolvingTicket : ''
    desktopShowCode.value = false
    desktopDecision.value = { accepted, id, name: item.name || shortId(id) }
    pending.value = pending.value.filter((device) => device.id !== id)
    await refresh()
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

/** 倒计时只在真的有二维码时才需要：没有码就没有唤醒。 */
let clockTimer: number | null = null

function stopClock(): void {
  if (clockTimer !== null) {
    window.clearInterval(clockTimer)
    clockTimer = null
  }
}

function ensureClock(): void {
  clock.value = Math.floor(Date.now() / 1000)
  const needed = expiresIn.value > 0 && document.visibilityState === 'visible'
  if (!needed) {
    stopClock()
    return
  }
  if (clockTimer === null) {
    clockTimer = window.setInterval(() => {
      clock.value = Math.floor(Date.now() / 1000)
      // 码过期了就没有继续走的理由。
      if (expiresIn.value === 0) stopClock()
    }, 1000)
  }
}

function isPairingForeground(): boolean {
  return document.visibilityState === 'visible' && document.hasFocus()
}

function updatePairingFocus(): void {
  pairingFocused.value = isPairingForeground()
}

function hidePairingCode(): void {
  pairingFocused.value = false
}

async function showCodeOnExplicitEntry(): Promise<void> {
  updatePairingFocus()
  if (!mounted || !props.pairOnOpen || !isDesktop.value || !pairingFocused.value
      || autoPairAttempted || busy.value || pairingSyncPending.value || error.value) return
  autoPairAttempted = true
  if (pending.value.length) return
  if (canUseTicket.value && (persistentPairing.value || expiresAt.value > Math.floor(Date.now() / 1000))) {
    desktopShowCode.value = true
    void refreshQr(ticket.value)
  } else {
    await createTicket({ foregroundOnly: true })
  }
}

/** 窗口重新可见 / 重新获得焦点时对齐一次；其余时间靠宿主推送。 */
function onVisibility(): void {
  updatePairingFocus()
  if (document.visibilityState !== 'visible') {
    stopClock()
    return
  }
  onFocus()
  ensureClock()
}

function onFocus(): void {
  updatePairingFocus()
  void refreshQuiet(true).then(async () => {
    await showCodeOnExplicitEntry()
    if (props.pairOnOpen && desktopLiveCode.value && !qrSvg.value && !qrError.value) void refreshQr(ticket.value)
  })
}

/** 连接详情用到的字段（手动刷新与推送两条路共用一份）。 */
function applyLive(raw: unknown): void {
  // 入参用 unknown 再收窄：两个调用点各自的内联类型只声明了自己关心的字段，写死成窄
  // 结构会让「没有公共字段」直接编译不过，而不是在运行时安全地忽略缺字段。
  const status = (raw || {}) as {
    path?: string
    deviceName?: string
    protocolError?: string | null
    layers?: { session?: string }
    devices?: Array<{ id: string; name: string; path: string; session: boolean; current: boolean }>
    pending?: PendingPairingDevice[]
    rttMs?: number
  }
  if (typeof status.path === 'string' && status.path) pathKind.value = status.path
  if (typeof status.rttMs === 'number') rttMs.value = status.rttMs
  if (typeof status.deviceName === 'string') currentDeviceName.value = status.deviceName
  if (typeof status.protocolError === 'string' || status.protocolError === null) {
    protocolError.value = status.protocolError || ''
  }
  if (status.layers) sessionResumed.value = status.layers.session === 'resumed'
  if (Array.isArray(status.devices)) onlineDevices.value = status.devices
  if (Array.isArray(status.pending)) pending.value = status.pending
  ensureClock()
}

/** 直连/中继的界面说法。 */
function pathText(kind: string): string {
  if (kind === 'direct') return t('直连')
  if (kind === 'relay') return t('经中继')
  return t('正在判定')
}

const pathLabel = computed(() => pathText(pathKind.value))

/**
 * 多设备在线时切换当前连接。
 *
 * 说明：(先按宿主的答复当场改，再取一次完整
 * 状态对齐；这样不会出现「切换了但徽标/会话还挂在旧设备」)。
 */
async function switchDevice(id: string): Promise<void> {
  busy.value = true
  error.value = ''
  try {
    const result = await call<{
      currentDevice?: string | null
      name?: string
      path?: string
      session?: boolean
    }>('p2p_switch_device', { id })
    if (result?.currentDevice) {
      peer.value = result.currentDevice
      currentDeviceName.value = result.name || ''
      pathKind.value = result.path || 'unknown'
      sessionResumed.value = result.session === true
      onlineDevices.value = onlineDevices.value.map((item) => ({
        ...item,
        current: item.id === result.currentDevice,
      }))
    }
    await refreshQuiet(true)
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

// Display only the static thumbnail of the already authenticated, saved peer.
// No dial, screenshot, arbitrary path, or persistent wallpaper cache.
const cardWallpaper = ref<{ peer: string; src: string } | null>(null)
const wallpaperVisible = ref(!document.hidden)
const wallpaperPeer = computed(() => !isDesktop.value && wallpaperVisible.value && !busy.value && usable.value
  && mobileCards.value.some(card => card.id === peer.value && !!card.saved?.ticket) ? peer.value : '')
let wallpaperRevision = 0
watch(wallpaperPeer, async expectedPeer => {
  const revision = ++wallpaperRevision
  cardWallpaper.value = null
  if (!expectedPeer) return
  const src = await readWallpaperThumbnail(expectedPeer)
  if (revision === wallpaperRevision && wallpaperPeer.value === expectedPeer && src) {
    cardWallpaper.value = { peer: expectedPeer, src }
  }
})
function wallpaperVisibilityChanged() { wallpaperVisible.value = !document.hidden }
onMounted(() => document.addEventListener('visibilitychange', wallpaperVisibilityChanged))
onUnmounted(() => {
  ++wallpaperRevision
  cardWallpaper.value = null
  document.removeEventListener('visibilitychange', wallpaperVisibilityChanged)
})

let mounted = false
const unlistenHost: Array<() => void> = []

function keepHostListener(unlisten: () => void): void {
  if (typeof unlisten !== 'function') return
  if (mounted) unlistenHost.push(unlisten)
  else unlisten()
}

onMounted(() => {
  mounted = true
  activeId.value = readActive()
  keepAlive.value = readKeepAlivePref()
  void syncConnectionService()
  updatePairingFocus()
  void refresh().then(showCodeOnExplicitEntry)
  ensureClock()
  window.addEventListener('sunday:back', onPairingBack, true)
  document.addEventListener('visibilitychange', onVisibility)
  window.addEventListener('focus', onFocus)
  window.addEventListener('blur', hidePairingCode)
  if (props.services || !host()) return
  void import('@tauri-apps/api/event').then(async ({ listen }) => {
    try {
      keepHostListener(await listen<{ stage?: string; outcome?: string; elapsedMs?: number }>('p2p-preparation', event => {
        if (activePairAttempt && busy.value && event.payload?.stage === 'endpoint_wait' && event.payload?.outcome === 'started') {
          progressText.value = '正在初始化手机网络（尚未发起电脑连接）…'
        }
      }))
      keepHostListener(await listen<{ phase?: string; reason?: string; pairingAttempt?: string }>('p2p-progress', (event) => {
        const phase = event.payload?.phase
        const why = event.payload?.reason || ''
        // 说明：“配对/连接/恢复会话分阶段可见”+(阶段由宿主推过来，
        // 界面不用等 3 秒轮询：等待对方 / 已配对 / 正在连 / 恢复会话 / 降级各有一句话)。
        if (phase === 'dialing') {
          if (!progressText.value) progressText.value = t('正在连接对方…')
        } else if (phase === 'pairing_pending' && activePairAttempt && event.payload?.pairingAttempt === activePairAttempt) {
          progressText.value = '等待电脑确认。请在电脑的设备连接页确认，手机会继续等待。'
        } else if (phase === 'waiting') {
          progressText.value = t('等待手机连接…')
        } else if (phase === 'connecting') {
          progressText.value = t('正在建立会话…')
        } else if (phase === 'connected') {
          progressText.value = t('已连上，正在切换到远程会话…')
        } else if (phase === 'degraded') {
          // 降级不停留在「已连接」：界面当场换成原因。
          view.value = 'degraded'
          reason.value = why
          progressText.value = explainStatus({ view: 'degraded', reason: why })
        } else if (phase === 'lost' || phase === 'failed' || phase === 'timeout') {
          view.value = 'offline'
          reason.value = ''
        }
      }))
    } catch {
      // 进度事件只是提示，缺了不影响连接。
    }
    try {
      // 说明：(宿主变了才推这一条：路径、在线设备、当前设备、会话)。
      keepHostListener(await listen<HostStatus>('p2p-state', (event) => {
        onStatusPush(event.payload)
      }))
    } catch {
      // 没有推送时界面仍能在切回窗口时对齐一次。
    }
  })
})

onUnmounted(() => {
  mounted = false
  pairingRevision++
  for (const unlisten of unlistenHost.splice(0)) unlisten()
  window.removeEventListener('sunday:back', onPairingBack, true)
  document.removeEventListener('visibilitychange', onVisibility)
  window.removeEventListener('focus', onFocus)
  window.removeEventListener('blur', hidePairingCode)
  stopClock()
  cancelActivePairAttempt()
  stopApprovalWait()
  window.clearTimeout(copyTimer)
})
</script>

<style scoped>
.device-alias-form { display:flex; gap:8px; align-items:end; flex-wrap:wrap; padding:8px 0; }
.device-alias-form label { display:flex; flex:1 1 150px; flex-direction:column; gap:4px; font-size:12px; }
.device-alias-form input { font:inherit; color:inherit; background:transparent; border:1px solid var(--theme-border, #8885); border-radius:var(--radius); padding:10px; min-width:0; }

.device-page__details {
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 10%, transparent);
  border-radius: 10px;
  padding: 8px 12px;
  font-size: 12px;
}

.device-page__details summary {
  cursor: pointer;
  opacity: 0.7;
}

.device-page__details dl {
  margin: 8px 0 0;
  display: grid;
  gap: 6px;
}

.device-page__details dt {
  display: inline;
  margin-right: 6px;
  opacity: 0.55;
}

.device-page__details dd {
  display: inline;
  margin: 0;
}

.device-page {
  display: grid;
  gap: var(--space-4);
}

.device-page:not(.device-page--desktop) .device-page__head {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
}

.device-page__intro {
  min-width: 0;
}

.device-page:not(.device-page--desktop) .device-page__title {
  margin: 0;
  font-size: 17px;
  font-weight: 650;
  letter-spacing: 0.01em;
}

.device-page:not(.device-page--desktop) .device-page__sub {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.6;
  opacity: 0.6;
}

.device-page__refresh {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 12%, transparent);
  border-radius: 999px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.device-page__refresh:hover:not(:disabled) {
  background: color-mix(in srgb, var(--theme-main-text) 6%, transparent);
}

.device-page__refresh:disabled {
  opacity: 0.4;
  cursor: default;
}

.device-page__service {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin: 0 0 12px;
  font-size: 12px;
  color: color-mix(in srgb, var(--theme-main-text) 62%, transparent);
}

.device-page__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: color-mix(in srgb, var(--theme-main-text) 28%, transparent);
}

.device-page__dot.is-live {
  background: var(--green, #3ecf8e);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--green, #3ecf8e) 18%, transparent);
}

.device-page__expiry {
  margin-left: auto;
  color: color-mix(in srgb, var(--theme-main-text) 45%, transparent);
  font-variant-numeric: tabular-nums;
}

.device-page__error {
  margin: 0;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--red) 12%, transparent);
  color: var(--red);
  font-size: 12px;
  line-height: 1.6;
}

/* ── 设备清单 ─────────────────────────────────────────── */
.device-list {
  display: grid;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.device-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px;
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 10%, transparent);
  border-radius: var(--radius);
  background: color-mix(in srgb, var(--theme-main-text) 2.5%, transparent);
  transition: border-color 0.18s ease, background 0.18s ease;
}

.device-item.is-active {
  border-color: color-mix(in srgb, var(--theme-main-text) 26%, transparent);
  background: color-mix(in srgb, var(--theme-main-text) 6%, transparent);
}

.device-item__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex: 0 0 auto;
  border-radius: 12px;
  background: color-mix(in srgb, var(--theme-main-text) 7%, transparent);
  opacity: 0.85;
}

.device-item__body {
  display: grid;
  gap: 3px;
  min-width: 0;
  flex: 1;
}

.device-item__name {
  font-size: 14px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.device-item__meta {
  font-size: 11.5px;
  line-height: 1.4;
  opacity: 0.55;
}

.device-item__badge {
  flex: 0 0 auto;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 11px;
  letter-spacing: 0.04em;
}

.device-item__badge.is-here {
  background: color-mix(in srgb, var(--green) 18%, transparent);
  color: var(--green);
}

.device-item__action {
  flex: 0 0 auto;
  padding: 8px 14px;
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 16%, transparent);
  border-radius: 999px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
}

.device-item__action:hover:not(:disabled) {
  background: color-mix(in srgb, var(--theme-main-text) 8%, transparent);
}

.device-item__action:disabled {
  opacity: 0.4;
  cursor: default;
}

.device-list__empty {
  padding: 18px 14px;
  border: 1px dashed color-mix(in srgb, var(--theme-main-text) 16%, transparent);
  border-radius: var(--radius);
  font-size: 12px;
  line-height: 1.7;
  opacity: 0.6;
}

/* ── 动作 ─────────────────────────────────────────────── */
.device-page__actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.device-page__button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 10px 16px;
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 14%, transparent);
  border-radius: var(--radius-sm);
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}

.device-page__button:not(.is-primary):hover:not(:disabled) {
  background: color-mix(in srgb, var(--theme-main-text) 6%, transparent);
}

.device-page__button.is-primary {
  background: var(--theme-control-solid, var(--theme-main-text));
  border-color: transparent;
  color: var(--theme-control-text, var(--theme-main-background));
  font-weight: 650;
}

/* 说明：(悬停保留主按钮的底色和文字反色配对)。 */
.device-page__button.is-primary:hover:not(:disabled) {
  filter: brightness(.94);
}

.device-page__button[data-p2p-generate] {
  justify-self: start;
}

.device-page__button:disabled {
  opacity: 0.45;
  cursor: default;
}

.device-page__foot {
  margin: 0;
  padding-top: 4px;
  font-size: 11.5px;
  line-height: 1.7;
  opacity: 0.42;
}

.device-page__progress {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  opacity: 0.66;
}

.device-page__paste {
  display: grid;
  gap: 8px;
}

.device-page__paste textarea {
  width: 100%;
  padding: 10px;
  border-radius: var(--radius-sm);
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 14%, transparent);
  background: color-mix(in srgb, var(--theme-main-text) 4%, transparent);
  color: inherit;
  font: 12px/1.6 ui-monospace, monospace;
  resize: vertical;
}

.device-page__toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: color-mix(in srgb, var(--theme-main-text) 62%, transparent);
  cursor: pointer;
  user-select: none;
}

.device-page__note.is-degraded {
  color: color-mix(in srgb, var(--theme-main-text) 82%, transparent);
  opacity: 0.9;
}

.device-page__note {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12.5px;
  opacity: 0.72;
}

.device-page__link {
  border: 0;
  padding: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-decoration: underline;
  cursor: pointer;
  opacity: 0.8;
}

/* ── 电脑端：二维码 ───────────────────────────────────── */
.pair-approval {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
}

.pair-approval__title {
  margin: 0;
  font-size: 14px;
  font-weight: 650;
}

.pair-card {
  display: flex;
  gap: 16px;
  align-items: flex-start;
  flex-wrap: wrap;
  padding: 14px;
}

.pair-card__qr {
  flex: 0 0 auto;
  /* 说明：(码本身已经瘦到四十来个格子，再把显示尺寸抬一点，
     模块边长就从三个像素变成将近四个，手机随手一拍就能对上)。 */
  width: 192px;
  height: 192px;
  padding: 8px;
  border-radius: var(--radius-sm);
  background: #ffffff;
}

.pair-card__qr :deep(svg) {
  display: block;
  width: 100%;
  height: 100%;
}

.pair-card__side {
  display: grid;
  flex: 1 1 220px;
  gap: 10px;
  min-width: 0;
}

.pair-card__hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  opacity: 0.66;
}

.pair-card__ticket {
  display: block;
  width: 100%;
  padding: 8px 10px;
  border: 0;
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--theme-main-text) 6%, transparent);
  color: inherit;
  text-align: left;
  user-select: text;
  min-width: 0;
  font: 12px/1.5 ui-monospace, monospace;
  /* 说明：(一行显示，超出用省略号；完整内容在 title 里，复制按钮也
     照旧复制全文，所以看得出这是条链接就够了)。 */
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* ── 可信设备 ─────────────────────────────────────────── */
.device-page__trusted {
  border-top: 1px solid color-mix(in srgb, var(--theme-main-text) 8%, transparent);
  padding-top: 10px;
}

.device-page__trusted summary {
  display: flex;
  gap: 8px;
  font-size: 12px;
  opacity: 0.66;
  cursor: pointer;
}

.device-page__trusted ul {
  display: grid;
  gap: 6px;
  margin: 10px 0 0;
  padding: 0;
  list-style: none;
}

.device-page__trusted li {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
}

.device-page__trusted li span {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  opacity: 0.72;
}

.device-page__trusted li button {
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 14%, transparent);
  border-radius: var(--radius-sm);
  background: transparent;
  color: inherit;
  padding: 3px 10px;
  font: inherit;
  font-size: 11.5px;
  cursor: pointer;
}

.desktop-pairing {
  display: grid;
  gap: var(--space-3);
  padding: var(--space-4);
}
.desktop-pairing__head,
.desktop-pairing__buttons {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.desktop-pairing__head {
  justify-content: space-between;
}
.desktop-pairing__head h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 650;
}
.desktop-pairing__head .device-page__service {
  margin: 0;
}
.desktop-pairing__next {
  margin: 0;
  font-size: 13px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.desktop-pairing [data-p2p-pending] > .desktop-pairing__next {
  margin-bottom: var(--space-2);
}
.desktop-pairing__empty {
  display: grid;
  gap: var(--space-3);
  justify-items: start;
}
.desktop-pairing__request {
  flex-wrap: wrap;
}
.desktop-pairing__request .device-item__body {
  flex: 1 1 120px;
}
.desktop-pairing__buttons {
  flex: 0 1 auto;
}
.desktop-pairing__stop {
  justify-self: start;
}
.desktop-pairing .device-page__link {
  font-size: 12px;
  line-height: 1.45;
  text-decoration: none;
}
.desktop-pairing .device-page__link:hover:not(:disabled),
.desktop-pairing .device-page__link:focus-visible {
  text-decoration: underline;
}
.desktop-pairing .pair-card {
  padding: 0;
}
.desktop-pairing__code {
  min-width: 0;
  font-size: 12px;
}
.desktop-pairing__code summary {
  cursor: pointer;
}
.desktop-pairing__code[open] .pair-card__ticket {
  margin-top: var(--space-2);
}
.desktop-pairing__advanced[open] > :not(summary) {
  margin-top: var(--space-2);
}
.device-cards__extra { display:flex; flex-wrap:wrap; align-items:center; gap:6px; }
/* One page surface in the personal center; no nested pairing modal. */
.device-page[data-inline-subpage="decision"] > :not(.sunday-app-dialog){display:none!important}
.device-page[data-inline-subpage="pairing"] > :not(.is-inline-pairing){display:none!important}
.device-page .is-inline-pairing{position:static!important;inset:auto!important;margin:0!important;padding:0!important;border:0!important;background:transparent!important;box-shadow:none!important;width:100%!important;max-width:none!important;max-height:none!important}
.device-page[data-center-embedded] .device-page__foot{font-size:13px;line-height:1.55;color:color-mix(in srgb,currentColor 65%,transparent)}
.device-page[data-center-embedded] .device-page__head{margin-bottom:4px}
.device-page[data-inline-subpage="files"] > :not(.device-file-sheet){display:none!important}
/* Reuse the pairing flow, but remove its separate sheet treatment in the center. */
.device-page .is-inline-pairing :deep(.sunrise){background:transparent;box-shadow:none;padding:0;border:0;min-height:0;}
.device-page .is-inline-pairing :deep(.hero img){max-height:180px;object-fit:contain;}
.device-page .is-inline-pairing :deep(.hero h3){font-size:21px;}
</style>
