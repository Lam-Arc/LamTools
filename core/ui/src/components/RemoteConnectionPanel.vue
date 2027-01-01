<template>
  <!-- user:“这个组内的 UI 设计与风格”+(桌面设备页使用共享标题、面板与错误反馈)。 -->
  <section class="device-page" :class="{ 'device-page--desktop': isDesktop, 'device-page--bento': isDesktop && desktopBento }" data-remote-connection :data-inline-subpage="embedded && appDecision ? 'decision' : embedded && (showAddDevice || showExtraPairing) ? 'pairing' : embedded && fileTarget ? 'files' : undefined">
    <header v-if="!isDesktop || !hideTitle" class="device-page__head" :class="{ 'sunday-page-heading': isDesktop }">
      <div class="device-page__intro">
        <h2 v-if="!hideTitle" class="device-page__title" data-section-heading :class="{ 'sunday-page-title': isDesktop }">{{ t("设备连接") }}</h2>
        <p v-if="!isDesktop" class="device-page__sub">
          {{ t("选择在哪里工作：这台手机，或一台配对过的电脑。") }}
        </p>
      </div>
      <button v-if="!isDesktop" class="device-page__refresh" type="button" :disabled="busy" @click="refresh">
        <RefreshCw :size="14" :stroke-width="2" aria-hidden="true" />
        {{ t("刷新") }}
      </button>
    </header>

    <p v-if="error" :class="isDesktop ? 'sunday-page-status sunday-page-status--error' : 'device-page__error'" role="alert"><SundayStatus kind="error">{{ isDesktop && !desktopMore ? t("操作未完成，可重试或在「更多」查看详情。") : error }}</SundayStatus> <ErrorFeedback area="Device connection" :error="error" /></p>

    <!-- 手机：设备清单。切换就发生在这里，输入框上方不再有第二个入口。 -->
    <template v-if="!isDesktop">
      <ul class="device-list">
        <li
          class="device-item"
          :class="{ 'is-active': activeId === 'local' }"
          @click="onRowClick('local')"
        >
          <span class="device-item__icon"><Smartphone :size="18" :stroke-width="1.9" aria-hidden="true" /></span>
          <span class="device-item__body">
            <span class="device-item__name">{{ t("本机") }}</span>
            <span class="device-item__meta">{{ t("这台手机 · 不需要连接") }}</span>
          </span>
          <span v-if="activeId === 'local'" class="device-item__badge is-here">{{ t("当前") }}</span>
          <button
            v-else
            class="device-item__action"
            type="button"
            :disabled="busy"
            data-device-switch="local"
            @click="switchTo('local')"
          >
            {{ t("切到本机") }}
          </button>
        </li>

        <li
          v-for="entry in paired"
          :key="entry.id"
          class="device-item"
          :class="{ 'is-active': activeId === entry.id }"
          @click="onRowClick(entry.id)"
        >
          <span class="device-item__icon"><Monitor :size="18" :stroke-width="1.9" aria-hidden="true" /></span>
          <span class="device-item__body">
            <span class="device-item__name">{{ entry.name }}</span>
            <span class="device-item__meta">
              {{ t("电脑 · 已配对") }}
              <template v-if="usable && peer === entry.id"> · {{ t("连接正常") }}</template>
              <template v-else-if="usable && peer !== entry.id"> · {{ t("未连接") }}</template>
            </span>
          </span>
          <span v-if="activeId === entry.id" class="device-item__badge is-here">{{ t("当前") }}</span>
          <button
            v-else
            class="device-item__action"
            type="button"
            :disabled="busy"
            :data-device-switch="entry.id"
            @click="switchTo(entry.id)"
          >
            {{ t("切换") }}
          </button>
        </li>

        <li v-if="paired.length === 0" class="device-list__empty">
          <SundayStatusMark kind="empty" :size="18" />
          {{ t("还没有配对的电脑。在电脑上打开「远程连接」生成二维码，然后下方扫码。") }}
        </li>
      </ul>

      <!-- user:“连接电脑用的不是二维码或长码吗”+(扫码和手动粘贴使用电脑生成的同一张配对票)。 -->
      <div class="device-page__actions">
        <button
          class="device-page__button is-primary"
          type="button"
          :disabled="busy"
          data-remote-scan
          @click="scan"
        >
          <QrCode :size="16" :stroke-width="2" aria-hidden="true" />
          {{ t("扫码连接电脑") }}
        </button>
        <button
          class="device-page__button"
          type="button"
          :disabled="busy"
          data-remote-paste-toggle
          @click="pasting = !pasting"
        >
          {{ pasting ? t("收起") : t("粘贴长码") }}
        </button>
      </div>

      <p v-if="busy && progressText" class="device-page__progress" role="status"><SundayStatusMark kind="loading" :size="18" />
        {{ progressText }}（{{ t("已等待 {0} 秒", { 0: elapsed }) }}）
      </p>

      <div v-if="pasting" class="device-page__paste">
        <textarea
          v-model="ticketInput"
          rows="3"
          spellcheck="false"
          :aria-label="t('配对长码')"
          placeholder="sunday3:…"
          data-remote-ticket-input
        />
        <button
          class="device-page__button is-primary"
          type="button"
          :disabled="busy || !ticketInput.trim()"
          @click="connect"
        >
          {{ t("连接这台电脑") }}
        </button>
      </div>

      <!-- user:“优先保证连接的稳定，减少无故断连”+(一个开关，不开就没有通知；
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

    <!-- user:“你让它尽可能的简化所有流程”+(优先显示唯一的下一步：出码、确认具体设备或查看配对结果)。 -->
    <template v-else>
      <div class="device-cards">
        <!-- user:“本机主要功能是被连接，其他设备是访问/管理”+(亮本机码、密码和本机管理放在一起；添加、访问和管理其他设备独立成区)。 -->
        <DeviceConnectionCard data-crossdesk-password-setup kind="computer" :local-label="t('本机设备')"
          :available="(hostCanAccept || (!remoteControlCandidate && hostPasswordConfigured)) && devicesKnown && !passwordSetupUnavailable && !protocolError && !serviceError" :name="localDeviceName || t('这台电脑')"
          :more-label="t('本机更多操作')" :expanded="desktopMore" @toggle-more="toggleDeviceMore(null)"
          :status="desktopStatusLabel" :current="!usable" :wallpaper="localWallpaper">
          <template #actions>
            <button v-if="hostStatusKnown && !running" type="button" class="device-pill device-pill--primary" :disabled="busy"
              data-host-enable @click="enableHost">{{ t('允许连接本机') }}</button>
            <button v-else type="button" class="device-pill device-pill--primary" :disabled="busy || !hostStatusKnown" data-open-local-invite
              @click="openPairingDialog"><QrCode :size="17" aria-hidden="true" />{{ t('我的配对码') }}</button>
            <button v-if="statusCanRetry && !embeddedPasswordCard" class="device-pill" type="button" :disabled="busy"
              @click="refreshHome">{{ t('重试') }}</button>
          </template>
          <template v-if="embeddedPasswordCard && running && !showAddDevice && !fileTarget && !pending.length" #visualSide>
            <iframe class="device-password-embedded" name="sunday-password-v1"
              src="https://sunday-card.localhost/v1/index.html" :title="t('连接密码')"
              sandbox="allow-scripts allow-same-origin" referrerpolicy="no-referrer"
              allow="camera 'none'; microphone 'none'; geolocation 'none'; clipboard-read 'none'; clipboard-write 'none'; display-capture 'none'; fullscreen 'none'" />
          </template>
          <!-- user:“为什么停止远控在本机卡片？远控操作不是对别的设备吗？”+(本机控制入站服务；出站连接只由实际会话控制)。 -->
          <template #more>
            <div class="device-cards__hosting">
              <SundaySwitch v-if="hostStatusKnown" data-host-access :model-value="running" :label="t('允许其他设备连接本机')"
                :disabled="busy || savingAutoConnect" @update:model-value="setHostAccess">
                {{ t('允许其他设备连接本机') }}
              </SundaySwitch>
              <label class="device-page__toggle">
                <input type="checkbox" class="sunday-checkbox" :checked="autoConnect"
                  :disabled="busy || savingAutoConnect" data-p2p-autoconnect @change="onAutoConnectChange" />
                <span>{{ t("启动 Sunday 时自动允许连接本机") }}</span>
              </label>
            </div>
            <div class="device-cards__extra">
              <button class="device-pill" type="button" :disabled="busy" data-host-refresh @click="refresh"><RefreshCw :size="14" aria-hidden="true" />{{ t("刷新状态") }}</button>
            </div>
          </template>
        </DeviceConnectionCard>
          <div v-if="pending.length" class="desktop-pairing home-pair" data-p2p-pending>
            <p class="desktop-pairing__next" role="status">{{ t("确认这次配对？") }}</p>
            <ul class="device-list">
              <li v-for="item in pending" :key="item.requestId || item.id" class="device-item desktop-pairing__request">
                <span class="device-item__icon"><Smartphone :size="18" :stroke-width="1.9" aria-hidden="true" /></span>
                <span class="device-item__body">
                  <span class="device-item__name">{{ item.name || t("新设备") }}</span>
                </span>
                <label v-if="remoteControlCandidate && item.requestId" class="desktop-pairing__permission">
                  <input v-model="remoteControlRequests" type="checkbox" :value="item.requestId" :disabled="busy" />
                  {{ t("允许此设备远控这台电脑") }}
                </label>
                <div class="desktop-pairing__buttons">
                  <button class="device-page__button is-primary" type="button" :disabled="busy" @click="decideDevice(item, true)">{{ t("确认") }}</button>
                  <button class="device-page__button" type="button" :disabled="busy" @click="decideDevice(item, false)">{{ t("拒绝") }}</button>
                </div>
              </li>
            </ul>
          </div>

        <p v-if="cardActionNotice" class="device-page__note" role="status">{{ cardActionNotice }}</p>
        <p v-if="desktopDecision && !pending.length" class="device-page__note" role="status">
          {{ desktopDecision.accepted ? t('已配对 {0}', { 0: desktopDecision.name }) : t('已拒绝 {0}，配对码未使用。', { 0: desktopDecision.name }) }}
        </p>
        <section class="device-cards__others" data-other-devices :aria-label="t('其他设备')">
          <div class="device-cards__toolbar">
            <h3>{{ t('其他设备') }}<span v-if="desktopCards.length">{{ desktopCards.length }}</span></h3>
            <button v-if="quickAddEnabled" type="button" class="home-more home-add-trigger" data-open-device-connection
              @click="openDeviceConnection?.()"><Plus :size="17" aria-hidden="true" />{{ t('添加设备') }}</button>
            <button v-else type="button" class="home-more home-add-trigger" data-global-add
              :aria-expanded="showAddDevice" @click="openAddDevice"><Plus :size="17" aria-hidden="true" />{{ t('添加设备') }}</button>
          </div>
          <div v-if="desktopCards.length" class="device-cards__peers">
            <DeviceConnectionCard v-for="card in desktopCards" :key="card.id" :name="card.name"
              :identity="card.identity" :more-label="(card.identity ? card.name + ' · ' + card.identity : card.name) + ' · ' + t('更多操作')" :expanded="expandedDevice === card.id" @toggle-more="toggleDeviceMore(card.id)"
              :available="peer === card.id && usable" :kind="card.saved ? 'computer' : 'unknown'" :status="deviceCardStatus(card.id)" :current="peer === card.id && usable">
              <template #actions>
                <button class="device-pill" type="button" :disabled="busy" :data-device-files="card.id"
                  @click="openPairedFiles(card.id)"><FolderUp :size="16" aria-hidden="true" />{{ t('文件传输') }}</button>
                <button v-if="card.saved?.ticket && openDeviceDesktop" class="device-pill" type="button" :disabled="busy"
                  :data-device-desktop="card.id" @click="openPairedDesktop(card.id)"><MonitorPlay :size="16" aria-hidden="true" />{{ t('远程桌面') }}</button>
              </template>
              <template #more>
                <div class="device-cards__extra">
                  <button v-if="onlineDevices.some(item => item.id === card.id && !item.current)" class="device-pill" type="button"
                    :disabled="busy" :data-device-current="card.id" @click="switchDevice(card.id)">{{ t('切换工作设备') }}</button>
                  <label v-if="card.trusted?.remote_control === true && remoteControlCandidate" class="device-page__toggle">
                    <input type="checkbox" :checked="card.trusted.remote_clipboard === true" :disabled="busy"
                      :aria-label="t('允许此设备同步剪贴板')" data-device-clipboard-permission @change="changeClipboardPermission(card.trusted, $event)" />
                    {{ t('剪贴板') }}
                  </label>
                  <template v-if="crossDeskRemotePermission && card.trusted && !card.trusted.remote_control">
                    <div v-if="remoteGrantTarget === card.id" class="device-remote-grant" role="group" :aria-label="t('确认远控授权')">
                      <span>{{ t('只允许这台设备远控本机。仍需验证连接密码，可随时撤回。') }}</span>
                      <div class="device-remote-grant__actions">
                        <button type="button" class="device-pill" :disabled="busy" @click="remoteGrantTarget = undefined">{{ t('取消') }}</button>
                        <button type="button" class="device-pill device-pill--primary" :disabled="busy"
                          data-device-confirm-remote-grant @click="grantCrossDeskControl(card.id)">{{ t('确认授权') }}</button>
                      </div>
                    </div>
                    <button v-else type="button" class="device-pill" :disabled="busy"
                      data-device-grant-remote-control @click="remoteGrantTarget = card.id">{{ t('允许远控') }}</button>
                  </template>
                  <button v-if="card.trusted?.remote_control === true" class="device-pill" type="button" :disabled="busy"
                    data-device-revoke-remote-control @click="revokeControl(card.id)">{{ t('只撤回远控') }}</button>
                  <button v-if="card.trusted" class="device-pill device-pill--danger" type="button" :disabled="busy" data-device-revoke
                    @click="confirmRevoke(card.id, card.name)">{{ t('撤销配对') }}</button>
                  <button v-if="!card.trusted && !onlineDevices.some(item => item.id === card.id && !item.current)"
                    class="device-pill" type="button" :disabled="busy" @click="refresh">{{ t('刷新状态') }}</button>
                </div>
              </template>
            </DeviceConnectionCard>
          </div>
          <p v-else-if="devicesKnown" class="device-cards__empty"><SundayStatus kind="empty">{{ t('还没有其他已配对设备') }}</SundayStatus></p>
        </section>
        <!-- user:“这里为什么不显示本机的码？”+(添加设备复用本机通行证；单独亮码仍无主动输入或代连)。 -->
        <component :is="embedded ? 'section' : 'dialog'" v-show="!embedded || showAddDevice || showExtraPairing" ref="pairingDialog" class="sunrise-host" :class="{'is-inline-pairing':embedded}" :aria-label="showExtraPairing ? t('我的配对码') : t('添加设备')"
          @close="onPairingDialogClosed" @keydown.esc.stop>
          <DevicePairingSheet v-if="(showExtraPairing || showAddDevice) && !pending.length" ref="pairingSheet"
            v-model="ticketInput" :screen="showExtraPairing ? 'local' : 'connect'"
            data-desktop-pairing :name="localDeviceName" :wallpaper="localWallpaper" :busy="busy || pendingApproval"
            :ticket="running && desktopLiveCode ? ticket : ''" :qr="running && desktopLiveCode ? qrSvg : ''" :copied="copied"
            :error="showAddDevice && pendingApproval ? '' : error"
            :status="showAddDevice ? pendingApproval ? error : busy ? progressText : desktopPairingMessage : ''"
            @back="closePairingSurface" @copy="copyTicket" @pair="showAddDevice && connect()">
            <template #qrState>
              <p v-if="!pairingFocused" role="status">{{ t('回到此窗口查看二维码') }}</p>
              <p v-else-if="pairingSyncPending || desktopGenerating || (qrLoading && !qrSvg)" role="status">
                {{ t('正在准备二维码…') }}
              </p>
              <p v-else-if="desktopLiveCode && qrError" role="alert" data-p2p-qr-error>
                {{ t('二维码生成失败。请重试，或使用配对码。') }}
                <button type="button" class="device-page__link" :disabled="busy || qrLoading" data-p2p-qr-retry
                  @click="refreshQr(ticket)">{{ t('重试') }}</button>
              </p>
              <p v-else-if="desktopCodeExpired" role="status">{{ t('二维码已过期') }}</p>
              <p v-if="desktopLiveCode && copyError" role="alert">{{ t('复制失败，请手动选中配对码。') }}</p>
              <template v-if="pairingFocused && !busy && !pendingApproval && !pairingSyncPending && !desktopLiveCode">
                <button v-if="!hostStatusKnown" type="button" @click="refreshHome">{{ t('刷新状态') }}</button>
                <button v-else-if="!running" type="button" data-p2p-generate @click="enableHost">{{ t('允许连接本机并显示配对码') }}</button>
                <button v-else type="button" data-p2p-generate @click="createTicket({ foregroundOnly: true })">
                  {{ desktopCodeExpired || error || serviceError ? t('重新生成二维码') : t('显示配对码') }}
                </button>
              </template>
            </template>
            <button v-if="showExtraPairing && desktopLiveCode" type="button" :disabled="busy" data-p2p-reissue
              @click="createTicket({ foregroundOnly: true, renew: true })">
              {{ persistentPairing ? t('重置配对码') : t('重新生成') }}
            </button>
          </DevicePairingSheet>
        </component>
        <RemoteFileTransfer v-if="fileTarget" :embedded="embedded" :service="fileManager" :target-name="fileTargetName" send-only
          close-label="返回设备连接" @close="fileTarget = ''" />
      </div>
      <template v-if="desktopMore">
      <!-- user:"只有业务真正可用才显示「已连接电脑」"+(view=connected 才说连上；
           降级必须给一句话原因，不能继续显示正常)。 -->
      <div v-if="statusHint && !usable" class="device-page__note is-degraded" data-p2p-status-hint>{{ statusHint }}</div>

      <!-- user:“解析失败即明确报错，不要静默”+(状态通道坏了就摆出来，不让界面继续显示旧状态)。 -->
      <p v-if="protocolError" class="device-page__error" data-p2p-protocol-error>
        {{ t("状态通道异常：{0}", { 0: protocolError }) }}
      </p>
      </template>
    </template>

    <!-- user:“真实路径显示：区分直连/中继，默认放在连接详情里，不占据主界面”+
         (主界面只说连上没连上；走直连还是经中继收进可展开的详情)。 -->
    <details v-if="connected && (!isDesktop || desktopMore)" class="device-page__details" data-p2p-path>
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

    <p v-if="!isDesktop" class="device-page__foot">
      {{ t("电脑上打开 Sunday，进入「远程连接」生成二维码，再用这里扫码；第一次连上之后，这台手机会记住它。") }}
    </p>

    <!-- 没有可信设备时整块不出现，避免空状态占位。 -->
    <details v-if="revoked.length || crossDeskRevocation" class="device-page__trusted">
      <summary>{{ t("已撤销的设备") }} <span>{{ revoked.length }}</span></summary>
      <p v-if="crossDeskRevocation === 'paused'" role="status" data-crossdesk-revocation>
        {{ t('Sunday 已暂停向此电脑所有配对设备分享远控密码。若有已连会话，请在 CrossDesk 的受控列表断开，然后更换本机密码，再回到 Sunday 的「远程桌面」登记。') }}
      </p>
      <p v-else-if="crossDeskRevocation === 'failed'" role="alert" data-crossdesk-revocation>
        {{ t('配对已撤销，但未能暂停配对远控。请在 CrossDesk 断开会话并更换本机密码。') }}
      </p>
      <button v-if="isDesktop && crossDeskRevocation" type="button" :disabled="busy" data-crossdesk-open-revocation @click="openCrossDeskForRevocation">
        {{ t('打开 CrossDesk') }}
      </button>
      <button v-if="isDesktop && crossDeskRevocation === 'failed'" type="button" :disabled="busy" data-crossdesk-retry @click="revoke(revocationDevice)">
        {{ t('重试暂停远控') }}
      </button>
      <!-- user:“允许撤销授权”+(撤销之后那台设备不该还能连；这里把被撤销的列出来，可以重新允许) -->
      <ul v-if="revoked.length">
        <li v-for="device in revoked" :key="device.id">
          <span :title="device.id">{{ device.name || shortId(device.id) }} · {{ t("已撤销") }}</span>
          <button type="button" :disabled="busy" :data-device-allow="device.id" @click="allow(device.id)">{{ t("重新允许") }}</button>
        </li>
      </ul>
    </details>

    <!-- user:“传输面板：在「远程连接」面板或文件屏里列出 transfers[]（方向、文件名、进度、
         状态），支持取消；失败可重试；完成后可「打开所在文件夹」”+
         (设备页是互传的落脚点：正在传的、传完的、收到过的都在同一块里，不用去别处找)。 -->
    <component :is="isDesktop ? 'details' : 'div'" v-if="(isDesktop && desktopMore) || mobileFileSend" :class="{ 'device-page__details': isDesktop }">
      <summary v-if="isDesktop">{{ t('文件传输') }}</summary>
    <TransferPanel
      :invoke="host() ?? undefined"
      :preview-services="services ? transferPreview : undefined"
      :send-only="!isDesktop && !mobileFileReceive"
      :mobile="!isDesktop"
      @retry="onTransferRetry"
    >
      <template v-if="mobileFileSend" #primary-action>
        <button type="button" data-send-selected-file :disabled="!connected || !peer || choosingTransfer" @click="chooseTransferFile">
          {{ t('发送文件') }}
        </button>
      </template>
    </TransferPanel>
    </component>

    <SundayAppDialog :open="!!appDecision" :embedded="embedded" :show-actions="true" danger :title="appDecision?.title || ''" :detail="appDecision?.detail || ''"
      :confirm-label="appDecision?.label || t('确认')" @cancel="appDecision = null" @confirm="acceptAppDecision" />
  </section>
</template>

<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import SundayAppDialog from '@/components/SundayAppDialog.vue'
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import { t } from '@/i18n/index.ts'

import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { FolderUp, Monitor, MonitorPlay, Plus, QrCode, RefreshCw, Smartphone  } from 'lucide-vue-next'
import type { RemoteConnectionServices } from '@/components/remoteConnectionServices.ts'
import TransferPanel from '@/components/TransferPanel.vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
import DevicePairingSheet from '@/components/DevicePairingSheet.vue'
import DeviceConnectionCard from '@/components/DeviceConnectionCard.vue'
import RemoteFileTransfer from '@/components/RemoteFileTransfer.vue'
import { remoteFileTransferService } from '@/remote-desktop/file-transfer'
import { sendAndroidSelectedFile } from '@/transfer/dispatch'

import {
  activateDevice,
  readDevices,
  readKeepAlivePref,
  readTicket,
  rememberDevice,
  saveConnectedDevice,
  saveKeepAlivePref,
  type PairedDevice,
} from '@/app/remoteSession.ts'
import { explainStatus, isAwaitingApproval, isUsable } from '@/app/remoteReconnect.ts'

/**
 * 设备连接页。
 *
 * user:“工作环境的切换从输入框挪到设备连接那个页面”“设备连接页面你也要重做一遍，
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
  desktopBento?: boolean
  openDeviceConnection?: () => void
  pairOnOpen?: boolean
  openDeviceDesktop?: (device: PairedDevice) => void
}>()
const emit = defineEmits<{ 'cards-ready': [] }>()
const localDeviceName = ref('')
// user:“更多操作去掉，放进‘。。。’”+(一张卡只显示自己的动作，null 为本机，undefined 为全部关闭)。
const expandedDevice = ref<string | null>()
const desktopMore = computed(() => expandedDevice.value === null)
const hostStatusKnown = ref(false)
const devicesKnown = ref(false)
const showExtraPairing = ref(false)
const quickAddEnabled = computed(() => props.platform === 'desktop' && props.desktopBento && Boolean(props.openDeviceConnection))
const pairingDialog = ref<HTMLDialogElement>()
const showAddDevice = ref(false)
const pairingSheet = ref<InstanceType<typeof DevicePairingSheet>>()
const fileTarget = ref('')
const cardActionNotice = ref('')
const fileTargetName = computed(() => desktopCards.value.find(card => card.id === fileTarget.value)?.name)
const fileManager = computed(() => remoteFileTransferService(fileTarget.value, { windowsOrdinary: true }))
function toggleDeviceMore(device: string | null) {
  remoteGrantTarget.value = undefined
  expandedDevice.value = expandedDevice.value === device ? undefined : device
  if (device && expandedDevice.value === device && isDesktop.value &&
      devices.value.some(item => item.id === device)) void refreshDesktopDevicePermissions()
}
// user:“交互测试”+(设备页展厅的传输区不订阅真实位置或文件事件)。
const transferPreview = { open: () => undefined }

const ticket = ref('')
const qrSvg = ref('')
const localWallpaper = ref('')
let localWallpaperReading = false
let localWallpaperRevision = 0

async function refreshLocalWallpaper() {
  const invoke = host()
  if (!mounted || !isDesktop.value || !running.value || !invoke || localWallpaperReading || localWallpaper.value) return
  localWallpaperReading = true
  const revision = localWallpaperRevision
  try {
    const value = await invoke('p2p_local_wallpaper_thumbnail') as { contentType?: string; dataBase64?: string } | null
    if (!mounted || revision !== localWallpaperRevision) return
    // The native owner returns a stripped small JPEG, never a path or remote URL.
    const data = value?.dataBase64
    if (value?.contentType === 'image/jpeg' && typeof data === 'string' && data.length > 0
        && data.length <= 43692 && /^[A-Za-z0-9+/]+={0,2}$/.test(data)) {
      localWallpaper.value = `data:image/jpeg;base64,${data}`
    }
  } catch { /* An older host or missing wallpaper keeps the placeholder. */ }
  finally { if (revision === localWallpaperRevision) localWallpaperReading = false }
}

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
type TrustedDevice = { id: string; name: string; remote_control?: boolean; remote_clipboard?: boolean }
const devices = ref<TrustedDevice[]>([])
const desktopCards = computed(() => {
  const known = new Map<string, { id: string; name: string; saved?: PairedDevice; trusted?: TrustedDevice }>()
  const revokedIds = new Set(revoked.value.map(item => item.id))
  for (const entry of devices.value) if (entry.id && !revokedIds.has(entry.id)) {
    known.set(entry.id, { id: entry.id, name: entry.name || shortId(entry.id), trusted: entry })
  }
  for (const entry of paired.value) if (entry.id && !revokedIds.has(entry.id)) {
    const prior = known.get(entry.id)
    known.set(entry.id, { ...prior, id: entry.id, name: entry.name || prior?.name || shortId(entry.id), saved: entry })
  }
  const cards = [...known.values()]
  return cards.map(card => ({
    ...card,
    identity: cards.some(item => item.id !== card.id && item.name === card.name) ? shortId(card.id) : undefined,
  }))
})
function deviceCardStatus(id: string) {
  if (peer.value === id && usable.value) return t('已配对 · 当前连接')
  if (onlineDevices.value.some(item => item.id === id)) return t('已配对 · 已连接')
  return t('已配对')
}
function openPairedDesktop(id: string) {
  const entry = desktopCards.value.find(card => card.id === id)?.saved
  cardActionNotice.value = ''
  if (entry && props.openDeviceDesktop) props.openDeviceDesktop(entry)
  else cardActionNotice.value = t('这台设备没有可用的远程桌面连接记录。')
}
function openPairedFiles(id: string) {
  const card = desktopCards.value.find(card => card.id === id)
  if (!card) return
  // The existing service checks this exact peer again on Send (supports an
  // active Android receiver, or the paired computer's resume address).

  error.value = ''
  fileTarget.value = id
}
const appDecision = ref<{ title:string; detail:string; label:string; action: () => void } | null>(null)
function acceptAppDecision() {
  const decision = appDecision.value
  appDecision.value = null
  if (!decision || busy.value || !mounted) return
  decision.action()
}
function confirmRevoke(id: string, name: string) {
  if (busy.value || appDecision.value || !devices.value.some(device => device.id === id)) return
  appDecision.value = { title: t('撤销配对'), detail: t('解除与 {0} 的配对后，需要重新配对才能连接。', { 0: name }),
    label: t('撤销配对'), action: () => { if (devices.value.some(device => device.id === id)) void revoke(id) } }
}
const remoteControlCandidate = ref(false)
const crossDeskRemotePermission = ref(false)
const remoteGrantTarget = ref<string>()
const remoteControlRequests = ref(new Set<string>())
const revoked = ref<Array<{ id: string; name: string }>>([])
const crossDeskRevocation = ref<'paused' | 'failed'>()
const revocationDevice = ref('')
/** 已经扫码、但还在等电脑确认的设备（宿主从 p2p-pairing.json 读出来）。 */
type PendingPairingDevice = { id: string; name: string; requestedAt?: number; expiresAt?: number; requestId?: string }
const pending = ref<PendingPairingDevice[]>([])
/** 手机扫了码，但电脑还没确认：界面靠它自动重试。 */
const pendingApproval = ref(false)
/** 手机：后台保持连接（前台服务）；桌面不显示这个开关。 */
const keepAlive = ref(true)
let approvalTimer: number | null = null
let approvalAttempts = 0
const paired = ref<PairedDevice[]>([])
const busy = ref(false)
const error = ref('')
const pasting = ref(false)
const desktopPairingMessage = ref('')
const desktopGenerating = ref(false)
const desktopShowCode = ref(false)
const desktopDecision = ref<{ accepted: boolean; id: string; name: string } | null>(null)
const desktopResolvedTicket = ref('')
const pairingFocused = ref(false)
const desktopLiveCode = computed(() =>
  desktopShowCode.value && canUseTicket.value && ticket.value.startsWith('sunday3:') && ticket.value !== desktopResolvedTicket.value
  && (!isDesktop.value || pairingFocused.value),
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
/**
 * user:“只有业务真正可用才显示「已连接电脑」”+(view==='connected' 才算可用；
 * degraded / connecting / offline 一律不算，哪怕隧道还活着)。
 */
// 空字符串表示「这个宿主没给 view」（旧宿主），必须传 undefined 才会回退到 connected。
const usable = computed(() => isUsable({ view: view.value || undefined, reason: reason.value, connected: connected.value }))
/**
 * 不可用时的一句话原因。
 *
 * user:“对端 Core 挂掉时必须降级显示”+(只有「本来连着、现在不成立」才提示；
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
 * user:“我切到本机之后它又变回去了”+(以前这里用 connected && peer 推断，隧道一连上就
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
const mobileFileSend = ref(false)
const mobileFileReceive = ref(false)
const choosingTransfer = ref(false)

/** 点整行就能切，不用先找到右边那颗按钮。 */
function onRowClick(id: string): void {
  if (busy.value || id === activeId.value) return
  void switchTo(id)
}

function host(): ((command: string, args?: Record<string, unknown>) => Promise<unknown>) | null {
  // user:“交互测试”+(隔离预览不连接或修改实际桌面设备)。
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

async function chooseTransferFile(): Promise<void> {
  const invoke = host()
  const expectedPeer = peer.value
  if (!invoke || choosingTransfer.value || !mobileFileSend.value || !connected.value || !expectedPeer) return
  choosingTransfer.value = true
  error.value = ''
  try {
    await sendAndroidSelectedFile(invoke, expectedPeer)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    choosingTransfer.value = false
  }
}

function shortId(id: string): string {
  return id.length > 12 ? `${id.slice(0, 6)}…${id.slice(-4)}` : id
}

// user:“全部处理并继续寻找”+(重试原传输，始终交给宿主查找原接收设备)。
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
}

interface HostStatus {
  localDeviceName?: string
  canSendSelectedFile?: boolean
  canReceiveOrdinaryFile?: boolean
  running?: boolean
  serving?: boolean
  connected?: boolean
  peer?: string | null
  ticket?: string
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
  if (typeof status.localDeviceName === 'string') localDeviceName.value = status.localDeviceName.trim()
  if (typeof status.running === 'boolean' || typeof status.serving === 'boolean') {
    hostStatusKnown.value = true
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
  mobileFileSend.value = props.platform === 'mobile' && status.canSendSelectedFile === true
  mobileFileReceive.value = props.platform === 'mobile' && status.canReceiveOrdinaryFile === true
  applyLive(status)
}

async function readStatus(): Promise<void> {
  const revision = pairingRevision
  const preferenceRevision = autoConnectRevision
  const status = await call<HostStatus>('p2p_status')
  if (!mounted) return
  if (!status) { hostStatusKnown.value = false; return }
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

let deviceListRevision = 0

async function readDeviceList(): Promise<void> {
  const revision = ++deviceListRevision
  const list = await call<{ devices?: TrustedDevice[]; revoked?: TrustedDevice[]; remoteControlCandidate?: boolean; crossDeskRemotePermission?: boolean }>('p2p_devices')
  if (!mounted || revision !== deviceListRevision) return
  devicesKnown.value = Array.isArray(list?.devices)
  remoteControlCandidate.value = isDesktop.value && list?.remoteControlCandidate === true
  crossDeskRemotePermission.value = isDesktop.value && list?.crossDeskRemotePermission === true
  if (!crossDeskRemotePermission.value || !list?.devices?.some(item => item.id === remoteGrantTarget.value)) {
    remoteGrantTarget.value = undefined
  }
  devices.value = list?.devices ?? []
  revoked.value = list?.revoked ?? []
}

async function refreshDesktopDevicePermissions(): Promise<void> {
  if (!mounted || !isDesktop.value || !running.value) return
  const expectedRevision = deviceListRevision + 1
  try {
    await readDeviceList()
  } catch {
    if (!mounted || expectedRevision !== deviceListRevision) return
    crossDeskRemotePermission.value = false
    remoteGrantTarget.value = undefined
  }
}

async function refresh(): Promise<void> {
  busy.value = true
  error.value = ''
  activeId.value = readActive()
  try {
    await readStatus()
    loadPaired()
    await readDeviceList()
  } catch (cause) {
    devicesKnown.value = false
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

/**
 * 静默轮询连接状态。
 *
 * user:“连上了电脑，但是它弹了一个错误”“我根本不知道卡在哪里了”+(手机连上或者断开，
 * 电脑这边应当自己变，而不是让用户盯着二维码猜；断开之后也还留着上一台的残影)。
 */
async function refreshQuiet(force = false): Promise<void> {
  // user:“确保视觉、功能和交互不退化”+(出票据后允许在忙碌状态内刷新有效期，普通轮询仍避开操作)。
  if (busy.value && !force) return
  try {
    await readStatus()
    loadPaired()
  } catch {
    // 轮询失败不打断用户正在做的事。
  }
}

// user:“三项全做”+(配对码和过期时间一起更新，旧图片和复制反馈随旧码清掉)。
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
  if (!canUseTicket.value || qrLoading.value || (isDesktop.value && !isPairingForeground())) return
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
      || (isDesktop.value && !isPairingForeground())) return
  const value = ticket.value
  const source = document.activeElement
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
    if (value !== ticket.value) return
    copyError.value = true
    if (document.activeElement === source && source?.matches('[data-p2p-copy]')) {
      pairingSheet.value?.selectTicket()
    }
  }
}

/** The ticket lists candidate addresses, not the route selected by Iroh. */
function startConnecting(): void {
  progressText.value = t('正在连接电脑…')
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
  busy.value = true
  error.value = ''
  try {
    // user:“点了切换电脑，重启一遍核心之后进去还在手机，再点还是这样”“要把后台退出
    // 再重进才行”+(启动阶段那次自动切换会留一个去重标记防止重载打转，可它在
    // sessionStorage 里，重载并不清；用户第二次亲手点，就被自己上一次的记录挡住了。
    // 既然是人主动选的，就把标记清掉，让这一次自动切换重新生效)。
    try {
      sessionStorage.removeItem('sunday.p2p.switched')
    } catch {
      // 存储不可用只是少了这层去重，不影响切换本身。
    }
    if (id === 'local') {
      activateDevice(null)
      // user:“我怎么从控制电脑切回手机”+(只清票据不够：宿主里的隧道还连着，重开之后
      // 又会按「已连接」走回电脑。切换必须先断掉现有隧道)。
      await call('p2p_disconnect').catch(() => undefined)
      void syncConnectionService()
      window.location.reload()
      return
    }
    const device = readDevices().find((item) => item.id === id)
    if (!device) throw new Error(t('这台电脑不在配对列表里了'))
    // user:“点了切换电脑…进去还在手机”+(以前只存票据就重载，重载时通道还没通，界面
    // 只能先落回本机，再赌后台拨号；拨号慢一点就一直停在本机。这里先连上再重载)。
    const name = isDesktop.value ? 'PC' : 'Phone'
    const result = await call<{ resume?: string; name?: string }>('p2p_connect', { ticket: device.ticket, name, timeoutMs: 45_000 })
    activateDevice(id)
    if (result?.resume) saveConnectedDevice(device.ticket, result.resume, result.name || device.name)
    window.location.reload()
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

/**
 * user:“记住用户是否开启远程访问（持久化，不依赖临时状态）”+(桌面这边勾上就落盘，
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

// The Windows host stops the whole inbound transport, not a single desktop viewer.
// This never rewrites the distinct startup preference or the trust list.
async function setHostAccess(allow: boolean): Promise<void> {
  if (!mounted || busy.value || savingAutoConnect.value
      || !hostStatusKnown.value || allow === running.value || !isPairingForeground()) return
  if (allow) return enableHost()
  if (appDecision.value) return
  appDecision.value = { title: t('停止接受连接？'),
    detail: t('已连接本机的设备会断开，正在接收的文件会中断。配对和启动设置不变。'),
    label: t('停止接受连接'), action: () => { void stopHostAccess() } }
}
async function stopHostAccess(): Promise<void> {
  if (!mounted || !running.value || busy.value || savingAutoConnect.value || !hostStatusKnown.value || !isPairingForeground()) return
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
  busy.value = true
  error.value = ''
  try {
    const result = await call<{ ticket?: string | null }>('p2p_scan')
    if (!result?.ticket) return
    ticketInput.value = result.ticket
    await connect()
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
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
  busy.value = true
  error.value = ''
  desktopPairingMessage.value = ''
  startConnecting()
  try {
    const result = await requestPairing(ticketInput.value.trim())
    if (isDesktop.value) {
      if (result?.peer) finishDesktopPairing(result)
      return
    }
    connected.value = Boolean(result?.peer)
    peer.value = result?.peer ?? ''
    if (result?.peer) {
      // user:“配对成功后建立持久设备信任，下次自动连接”+(把当前票换成 sunday1 地址票；
      // sunday2 只有 5 分钟，不能当长期凭据。设备清单也用它，切换时才不用重扫)。
      saveConnectedDevice(ticketInput.value.trim(), result.resume ?? '', result.name || shortId(result.peer))
      void syncConnectionService()
      loadPaired()
    }
    window.location.reload()
  } catch (cause) {
    const message = String(cause)
    // user:“电脑显示待确认设备，用户确认配对”+(扫码后只是提出申请；明确告诉用户
    // 去电脑上点确认，而不是把「还没确认」说成连接失败)。
    if (isAwaitingApproval(message)) {
      pendingApproval.value = true
      error.value = t('等待电脑确认：请在电脑的「设备连接」页点「确认」，确认后会自动连上。')
      startApprovalWait(ticketInput.value.trim())
    } else {
      error.value = message
      if (!isDesktop.value) pasting.value = true
    }
  } finally {
    busy.value = false
    stopConnecting()
  }
}

function requestPairing(ticket: string) {
  return call<{ peer?: string; name?: string; resume?: string }>(
    isDesktop.value ? 'p2p_pair_desktop' : 'p2p_connect',
    isDesktop.value ? { ticket } : { ticket, name: 'Phone', pairingIntent: true },
  )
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
function startApprovalWait(ticket: string): void {
  if (approvalTimer !== null || !ticket) return
  const tick = async () => {
    approvalTimer = null
    approvalAttempts += 1
    if (!pendingApproval.value || approvalAttempts > 60) {
      if (pendingApproval.value) {
        pendingApproval.value = false
        error.value = t('等待确认超时，请重新配对。')
      }
      stopApprovalWait()
      return
    }
    try {
      const result = await requestPairing(ticket)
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
  if (approvalTimer !== null) {
    window.clearTimeout(approvalTimer)
    approvalTimer = null
  }
  approvalAttempts = 0
}

async function allow(id: string): Promise<void> {
  busy.value = true
  try {
    await call('p2p_allow', { id })
    await refresh()
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

async function revoke(id: string): Promise<void> {
  busy.value = true
  try {
    const result = await call<{ crossDesk?: 'paused' | 'failed' }>('p2p_revoke', { id })
    revocationDevice.value = id
    if (result?.crossDesk === 'paused' || result?.crossDesk === 'failed') {
      crossDeskRevocation.value = result.crossDesk
    }
    await refresh()
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

async function openCrossDeskForRevocation(): Promise<void> {
  try {
    await call('crossdesk_open')
  } catch (cause) {
    error.value = String(cause)
  }
}

async function changeClipboardPermission(device: TrustedDevice, event: Event): Promise<void> {
  if (busy.value || !isDesktop.value || !remoteControlCandidate.value || device.remote_control !== true) return
  const checkbox = event.currentTarget as HTMLInputElement
  const allowed = checkbox.checked
  busy.value = true
  error.value = ''
  try {
    const result = await call<{ ok?: boolean; allowed?: boolean }>('p2p_clipboard_permission', { id: device.id, allowed })
    if (result?.ok !== true || result.allowed !== allowed) throw new Error(t("未确认剪贴板权限"))
    devices.value = devices.value.map(item => item.id === device.id ? { ...item, remote_clipboard: allowed } : item)
  } catch (cause) {
    checkbox.checked = device.remote_clipboard === true
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

async function grantCrossDeskControl(id: string): Promise<void> {
  if (!isDesktop.value || !crossDeskRemotePermission.value || busy.value ||
      expandedDevice.value !== id || remoteGrantTarget.value !== id ||
      !devices.value.some(device => device.id === id && device.remote_control !== true)) return
  busy.value = true
  error.value = ''
  remoteGrantTarget.value = undefined
  try {
    const receipt = await call<{ ok?: boolean; allowed?: boolean }>('p2p_grant_remote_control', { id })
    if (receipt?.ok !== true || receipt.allowed !== true) throw new Error(t('未能确认远控授权'))
    deviceListRevision++
    devices.value = devices.value.map(device => device.id === id ? { ...device, remote_control: true } : device)
  } catch {
    error.value = t('未能确认远控授权')
  } finally {
    busy.value = false
  }
}
async function revokeControl(id: string): Promise<void> {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const result = await call<{ ok?: boolean }>('p2p_revoke_remote_control', { id })
    if (result?.ok !== true) throw new Error(t("未确认撤回远控"))
    deviceListRevision++
    devices.value = devices.value.map(device => device.id === id ? { ...device, remote_control: false, remote_clipboard: false } : device)
  } catch (cause) {
    error.value = String(cause)
  } finally {
    busy.value = false
  }
}

async function decideDevice(item: PendingPairingDevice, accepted: boolean): Promise<void> {
  const { id, requestId } = item
  if (busy.value || !pending.value.some(device => device.id === id && device.requestId === requestId)) return
  if (!requestId) {
    error.value = t('无法处理这条配对申请，请刷新后重试。')
    return
  }
  const resolvingTicket = ticket.value
  busy.value = true
  error.value = ''
  try {
    const remoteControl = accepted && remoteControlCandidate.value && remoteControlRequests.value.has(requestId)
    const result = await call<{ ok?: boolean }>(accepted ? 'p2p_confirm_device' : 'p2p_reject_device',
      { id, requestId, ...(remoteControl ? { remoteControl: true } : {}) })
    if (result?.ok !== true) throw new Error(t('无法处理这条配对申请，请刷新后重试。'))
    desktopResolvedTicket.value = accepted ? resolvingTicket : ''
    desktopShowCode.value = false
    desktopDecision.value = { accepted, id, name: item.name || shortId(id) }
    pending.value = pending.value.filter((device) => device.id !== id)
    remoteControlRequests.value.delete(requestId)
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
  stopPasswordSetupPoll()
}

type PasswordSetupStatus = 'idle' | 'waiting' | 'confirmed' | 'rejected' | 'unknown'
  | 'not-submitted' | 'unavailable' | 'busy'
const passwordSetupMessages: Record<PasswordSetupStatus, string> = {
  idle: '首次使用，请在本机设置密码。已有密码，可直接到平板连接。',
  waiting: '请在本机窗口设置密码，并等待确认。',
  confirmed: '打开 Sunday 的「远程桌面」，点已配对的电脑；若要求密码，按本机显示的大小写输入。',
  rejected: '密码设置未通过，请重试。',
  unknown: '未能确认密码是否设置成功。请在连接恢复后重试。',
  'not-submitted': '未提交密码，原有设置不变。',
  unavailable: '远控服务暂不可用，连接恢复后可再设置。',
  busy: '有远控或密码设置正在进行。请结束当前操作后重试。',
}
const passwordSetupSupported = ref(false)
const passwordSetupUnavailable = ref(false)
const passwordSetupUnsupported = ref(false)
const passwordSetupHasPassword = ref<boolean | null>(null)
const embeddedPasswordCard = ref(false)
let passwordOwnerGeneration: string | undefined
let passwordSetupStatus: PasswordSetupStatus = 'idle'
let passwordSetupReading = false
let passwordSetupTimer: number | undefined
let passwordSetupBootstrapReads = 0
let passwordSetupRevision = 0

function passwordSetupBridge() {
  return isDesktop.value && !props.services ? host() : null
}

function stopPasswordSetupPoll() {
  if (passwordSetupTimer !== undefined) window.clearTimeout(passwordSetupTimer)
  passwordSetupTimer = undefined
}

function schedulePasswordSetupPoll() {
  stopPasswordSetupPoll()
  if (!mounted || !isPairingForeground()) return
  const editing = passwordSetupStatus === 'waiting'
  const readingInitialPassword = !editing && passwordSetupHasPassword.value === null
  if (readingInitialPassword && passwordSetupBootstrapReads >= 4) return
  if (!editing && !readingInitialPassword && passwordSetupStatus !== 'confirmed' && !passwordSetupSupported.value) return
  passwordSetupTimer = window.setTimeout(() => {
    passwordSetupTimer = undefined
    if (readingInitialPassword) passwordSetupBootstrapReads += 1
    void refreshPasswordSetup()
  }, editing ? 750 : readingInitialPassword ? 1800 : 12000)
}

type LocalPasswordReply = { supported?: unknown; status?: unknown; hasPassword?: unknown; presenceKnown?: unknown; embedded?: unknown; generation?: unknown }

function passwordSetupFailed(unsupported = false) {
  passwordSetupStatus = 'unavailable'
  passwordSetupUnsupported.value = unsupported
  if (unsupported) embeddedPasswordCard.value = false
  passwordSetupUnavailable.value = !unsupported
  // A failing read is unrelated to whether the host still has a password.
  // The next authenticated owner/revision or a true stop can reset that fact.
}

function applyPasswordSetup(raw: unknown, probe: boolean) {
  const result = raw as LocalPasswordReply | null
  if (!result || result.supported !== true) {
    if (probe && passwordSetupHasPassword.value === null) passwordSetupSupported.value = false
    passwordSetupFailed(probe && result?.supported === false)
    return
  }
  const status = result.status
  if (typeof status !== 'string' || !Object.prototype.hasOwnProperty.call(passwordSetupMessages, status) || status === 'unavailable') {
    passwordSetupFailed()
    return
  }
  passwordSetupSupported.value = true
  passwordSetupUnsupported.value = false
  passwordSetupUnavailable.value = false
  passwordSetupStatus = status as PasswordSetupStatus
  if (probe && result) {
    // This is only an authoritative local presence/status result. Password
    // input and presentation never go through this ordinary page or invoke.
    if (typeof result.embedded === 'boolean') embeddedPasswordCard.value = result.embedded
    if (typeof result.generation === 'string' && /^[1-9][0-9]{0,19}$/.test(result.generation)) {
      if (passwordOwnerGeneration && passwordOwnerGeneration !== result.generation) passwordSetupHasPassword.value = null
      passwordOwnerGeneration = result.generation
    }
    if (result.hasPassword === true ||
        (result.hasPassword === false && result.presenceKnown === true)) passwordSetupHasPassword.value = result.hasPassword
  }
}

async function refreshPasswordSetup() {
  const invoke = passwordSetupBridge()
  if (!mounted || !invoke || !isPairingForeground() || passwordSetupReading) return
  passwordSetupReading = true
  const revision = passwordSetupRevision
  try {
    const result = await invoke('p2p_crossdesk_password_settings_state')
    if (mounted && revision === passwordSetupRevision) applyPasswordSetup(result, true)
  } catch {
    if (mounted && revision === passwordSetupRevision) passwordSetupFailed()
  } finally {
    passwordSetupReading = false
    schedulePasswordSetupPoll()
  }
}

watch(running, (isRunning) => {
  if (isRunning) {
    passwordSetupBootstrapReads = 0
    void refreshPasswordSetup()
    // A restored tab can mount before the native broker reports readiness.
    void refreshDesktopDevicePermissions()
  }
  else {
    if (isDesktop.value) {
      deviceListRevision++
      crossDeskRemotePermission.value = false
      remoteGrantTarget.value = undefined
    }
    passwordSetupHasPassword.value = null
    embeddedPasswordCard.value = false
    passwordOwnerGeneration = undefined
    passwordSetupSupported.value = false
    passwordSetupUnavailable.value = false
    passwordSetupRevision++
  }
})

const pairingAtHome = computed(() => hostStatusKnown.value && running.value && devicesKnown.value && remoteControlCandidate.value &&
  !devices.value.some(device => device.remote_control === true))
const hostCanAccept = computed(() => running.value && devicesKnown.value && remoteControlCandidate.value &&
  devices.value.some(device => device.remote_control === true) && !protocolError.value && !serviceError.value &&
  passwordSetupSupported.value && !passwordSetupUnavailable.value && passwordSetupHasPassword.value === true)
// The Browser subpage never falls back to the historical separate dialog.
const hostPasswordConfigured = computed(() => running.value && passwordSetupSupported.value &&
  passwordSetupHasPassword.value === true)
watch(() => pending.value.length, (count) => {
  if (count && pairingSurfaceOpen()) closePairingSurface()
})
watch(() => fileTarget.value && !desktopCards.value.some(item => item.id === fileTarget.value), (noLongerPaired) => {
  if (noLongerPaired) fileTarget.value = ''
})
const statusCanRetry = computed(() => !busy.value && (Boolean(error.value) || !hostStatusKnown.value ||
  (running.value && (!devicesKnown.value || passwordSetupUnavailable.value || Boolean(serviceError.value) || Boolean(protocolError.value)))))
const desktopStatusLabel = computed(() => {
  if (!hostStatusKnown.value) return t(busy.value ? '正在读取状态…' : '状态未知')
  if (!running.value) return t(desktopGenerating.value ? '正在启用…' : '本机已停止接受连接')
  if (protocolError.value || serviceError.value || passwordSetupUnavailable.value) return t('服务暂不可用')
  if (pending.value.length) return t('等待确认配对')
  if (!devicesKnown.value) return t('设备状态未知')
  // p2p_devices.remoteControlCandidate describes the optional legacy native
  // feature, not CrossDesk Original's password or picture readiness.
  if (!remoteControlCandidate.value && hostPasswordConfigured.value) {
    if (!devices.value.length) return t('等待手机配对')
    if (crossDeskRemotePermission.value && !devices.value.some(device => device.remote_control === true)) {
      return t('已配对 · 尚未授权远控')
    }
    return t('已配对 · 远控密码已就绪')
  }
  if (passwordSetupUnsupported.value) return t('当前版本未提供远控密码服务')
  if (!devices.value.length) return t('等待手机配对')
  if (pairingAtHome.value) return t('设备尚未获准远控')
  if (view.value === 'degraded') return t('连接中断')
  if (hostCanAccept.value) return t('允许连接本机')
  return t('等待连接密码就绪')
})
async function refreshHome() {
  await Promise.all([refresh(), refreshPasswordSetup()])
  await showCodeOnExplicitEntry()
}
async function enableHost() {
  if (!mounted || busy.value || !hostStatusKnown.value || running.value || !isPairingForeground()) return
  // Start the existing server and obtain its own ticket; don't start a second media path.
  await createTicket({ foregroundOnly: true })
  if (!mounted || !running.value) return
  await refreshHome()
}
// user:“这个设计稿可以，做吧”+(只在明确出示时读取原有邀请；返回时取下明文与二维码，不重启服务)。
function pairingSurfaceOpen(){return props.embedded ? showAddDevice.value || showExtraPairing.value : Boolean(pairingDialog.value?.open)}
function closePairingSurface(){ if(props.embedded) onPairingDialogClosed(); else pairingDialog.value?.close() }
function goBack(){if(appDecision.value){appDecision.value=null;return true}if(pairingSurfaceOpen()){closePairingSurface();return true}if(fileTarget.value){fileTarget.value='';return true}return false}
defineExpose({goBack})
async function openAddDevice() {
  const dialog = pairingDialog.value
  if (!dialog || pairingSurfaceOpen() || pending.value.length) return
  if (!pendingApproval.value && !busy.value) {
    error.value = ''
    desktopPairingMessage.value = ''
  }
  showAddDevice.value = true
  showExtraPairing.value = false
  await nextTick()
  if (!mounted || pending.value.length || (!props.embedded && dialog.open)) return
  if (!props.embedded) dialog.showModal()
  pairingSheet.value?.focusHeading()
  await showCodeOnExplicitEntry()
}
async function openPairingDialog() {
  if (!hostStatusKnown.value || !running.value) return
  const dialog = pairingDialog.value
  if (!dialog || pairingSurfaceOpen() || pending.value.length) return
  if (!pendingApproval.value && !busy.value) error.value = ''
  showAddDevice.value = false
  showExtraPairing.value = true
  await nextTick()
  if (!mounted || pending.value.length) return
  if (!props.embedded && !dialog.open) dialog.showModal()
  pairingSheet.value?.focusHeading()
  await showCodeOnExplicitEntry()
  if (!pairingSurfaceOpen() || !showExtraPairing.value || pending.value.length || busy.value || pairingSyncPending.value) return
  if (running.value && !desktopLiveCode.value) await createTicket({ foregroundOnly: true })
}
function onPairingDialogClosed() {
  if (!props.embedded && pairingDialog.value?.open) return
  showExtraPairing.value = false
  showAddDevice.value = false
  if (!busy.value && !pendingApproval.value) ticketInput.value = ''
}
async function showCodeOnExplicitEntry(): Promise<void> {
  updatePairingFocus()
  if (!mounted || !isDesktop.value || !pairingFocused.value || !hostStatusKnown.value || !running.value
      || !devicesKnown.value || !(pairingAtHome.value || showExtraPairing.value || showAddDevice.value)
      || busy.value || pairingSyncPending.value || error.value || pending.value.length) return
  if (canUseTicket.value && ticket.value !== desktopResolvedTicket.value) {
    desktopShowCode.value = true
    if (!qrSvg.value && !qrError.value) void refreshQr(ticket.value)
  }
  // Opening or focusing this page must never restart a stopped server. A live
  // status carries its own ticket. An expired / missing code needs the explicit
  // local retry button, never an automatic p2p_ticket (which can spawn a host).
}
watch([pairingAtHome, running], ([needs, enabled]) => {
  if (!enabled || !needs) desktopShowCode.value = false
  if (needs) void showCodeOnExplicitEntry()
})
/** 窗口重新可见 / 重新获得焦点时对齐一次；其余时间靠宿主推送。 */
function onVisibility(): void {
  updatePairingFocus()
  if (document.visibilityState !== 'visible') {
    stopPasswordSetupPoll()
    stopClock()
    return
  }
  onFocus()
  ensureClock()
}

function onFocus(): void {
  updatePairingFocus()
  void refreshPasswordSetup()
  void refreshQuiet(true).then(async () => {
    await showCodeOnExplicitEntry()
    if (isDesktop.value && desktopLiveCode.value && !qrSvg.value && !qrError.value) void refreshQr(ticket.value)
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
 * user:“设备切换：多设备时切换当前连接，状态随之更新”+(先按宿主的答复当场改，再取一次完整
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

let mounted = false
const unlistenHost: Array<() => void> = []

function keepHostListener(unlisten: () => void): void {
  if (typeof unlisten !== 'function') return
  if (mounted) unlistenHost.push(unlisten)
  else unlisten()
}

// user:“这个用对应设备桌面壁纸”+(设备列表和出码页只复用本机缩略图，普通设置入口也可见)。
watch([isDesktop, running, showExtraPairing], () => {
  if (!running.value || !isDesktop.value) {
    localWallpaperRevision++
    localWallpaperReading = false
    localWallpaper.value = ''
  } else {
    // The local device card also displays this existing static thumbnail.
    void refreshLocalWallpaper()
  }
})

onMounted(() => {
  mounted = true
  void refreshPasswordSetup()
  activeId.value = readActive()
  keepAlive.value = readKeepAlivePref()
  void syncConnectionService()
  updatePairingFocus()
  void refresh().then(() => {
    // user:“优化现有的，但是不加新功能”+(首次读取设备并渲染可用操作后，通知远程桌面页恢复键盘焦点。)
    if (isDesktop.value && props.desktopBento) {
      void nextTick(() => { if (mounted) emit('cards-ready') })
    }
    // Navigation from the quick card only reveals the existing add UI. It
    // never starts the server or issues/changes a ticket on page entry.
    if (mounted && isDesktop.value && props.pairOnOpen) {
      void openAddDevice()
    }
    return showCodeOnExplicitEntry()
  })
  ensureClock()
  document.addEventListener('visibilitychange', onVisibility)
  window.addEventListener('focus', onFocus)
  window.addEventListener('blur', hidePairingCode)
  if (props.services || !host()) return
  void import('@tauri-apps/api/event').then(async ({ listen }) => {
    try {
      keepHostListener(await listen<{ phase?: string; reason?: string }>('p2p-progress', (event) => {
        const phase = event.payload?.phase
        const why = event.payload?.reason || ''
        // user:“扫码后立刻有反馈”“配对/连接/恢复会话分阶段可见”+(阶段由宿主推过来，
        // 界面不用等 3 秒轮询：等待对方 / 已配对 / 正在连 / 恢复会话 / 降级各有一句话)。
        if (phase === 'dialing') {
          if (!progressText.value) progressText.value = t('正在连接对方…')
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
      // user:“清理无效轮询与监听”+(宿主变了才推这一条：路径、在线设备、当前设备、会话)。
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
  localWallpaperRevision++
  localWallpaper.value = ''
  passwordSetupRevision++
  stopPasswordSetupPoll()
  pairingRevision++
  for (const unlisten of unlistenHost.splice(0)) unlisten()
  document.removeEventListener('visibilitychange', onVisibility)
  window.removeEventListener('focus', onFocus)
  window.removeEventListener('blur', hidePairingCode)
  stopClock()
  stopApprovalWait()
  window.clearTimeout(copyTimer)
})
</script>

<style scoped>
.device-remote-grant {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  min-width: 0; width: 100%; gap: 8px 12px;
  color: var(--theme-main-text); font-size: .875rem;
}
.device-remote-grant__actions {
  display: flex; flex: none; gap: 6px; margin-inline-start: auto;
}
.device-password-embedded {
  display:block; width:min(256px,calc(100cqi - 36px)); height:96px;
  border:0; background:transparent; color-scheme:light dark;
}
@container device (max-width:390px) {
  [data-crossdesk-password-setup] [data-open-local-invite]{ flex:0 1 auto; padding-inline:12px; }
}
@container device (max-width:286px) {
  .device-password-embedded { width:min(256px,calc(100cqi - 20px)); }
}

.device-page__details {
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 10%, transparent);
  border-radius: 10px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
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
  opacity: 0.75;
}

.device-page__refresh {
  margin-left: auto;
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
  padding: 6px 12px;
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 12%, transparent);
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.device-page__refresh > svg { flex: none; }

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
  corner-shape: round;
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
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--red) 12%, transparent);
  /* Keep meaningful failure copy readable on the light and dark surfaces. */
  color: color-mix(in srgb, var(--red) 42%, var(--settings-main-text, var(--theme-main-text)));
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
  corner-shape: var(--sunday-g2-corner, superellipse(2));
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
  corner-shape: var(--sunday-g2-corner, superellipse(2));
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

/* This list is the mobile work-device selector. Distinct instance suffixes
   must remain visible, rather than truncating two names to the same prefix. */
.device-page:not(.device-page--desktop) .device-item__name {
  overflow: visible;
  white-space: normal;
  text-overflow: clip;
  overflow-wrap: anywhere;
  line-height: 1.4;
}

.device-item__meta {
  font-size: 11.5px;
  line-height: 1.4;
  opacity: 0.75;
}

.device-item__badge {
  flex: 0 0 auto;
  padding: 3px 10px;
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  font-size: 11px;
  letter-spacing: 0.04em;
}

.device-item__badge.is-here {
  background: color-mix(in srgb, var(--green) 18%, transparent);
  color: color-mix(in srgb, var(--green) 35%, var(--settings-main-text, var(--theme-main-text)));
}

.device-item__action {
  flex: 0 0 auto;
  padding: 8px 14px;
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 16%, transparent);
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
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
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  font-size: 12px;
  line-height: 1.7;
  opacity: 0.75;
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
  corner-shape: var(--sunday-g2-corner, superellipse(2));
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
  background: var(--settings-control-solid, var(--theme-control-solid, var(--theme-main-text)));
  border-color: transparent;
  color: var(--settings-control-text, var(--theme-control-text, var(--theme-main-background)));
  font-weight: 650;
}

/* user:“桌面端的通用 UI 也公式化过一遍”+(悬停保留主按钮的底色和文字反色配对)。 */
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
  corner-shape: var(--sunday-g2-corner, superellipse(2));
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
  display: grid;
  justify-items: center;
  gap: 10px;
  min-width: 0;
}

.pair-card__qr {
  box-sizing: border-box;
  width: min(100%, 336px);
  aspect-ratio: 1;
  padding: clamp(8px, 3vw, 12px);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: #ffffff;
}

.pair-card__qr :deep(svg) {
  display: block;
  width: 100%;
  height: 100%;
}

.pair-card__code {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: stretch;
  gap: 6px;
  width: min(100%, 336px);
  min-width: 0;
}
.pair-card__copy {
  min-width: 44px;
  min-height: 40px;
  justify-content: center;
}
.pair-card__announcement {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}

.pair-card__hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  opacity: 0.66;
}

.pair-card__ticket {
  position: relative;
  box-sizing: border-box;
  align-content: center;
  display: block;
  width: 100%;
  padding: 8px 10px;
  border: 0;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-main-text) 6%, transparent);
  color: inherit;
  text-align: left;
  user-select: all;
  min-width: 0;
  font: 12px/1.5 ui-monospace, monospace;
}
.pair-card__ticket code {
  display: block;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pair-card__input {
  position: absolute;
  inset: 0;
  box-sizing: border-box;
  width: 100%;
  padding: 8px 10px;
  border: 0;
  border-radius: inherit;
  corner-shape: inherit;
  background: var(--theme-main-solid, #20242c);
  color: inherit;
  font: inherit;
  opacity: 0;
}
.pair-card__input:focus { opacity: 1; }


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
  corner-shape: var(--sunday-g2-corner, superellipse(2));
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

/* The host, its next action and disclosure share one row. No changes to rail,
   pairing ticket issuance, password prompts, or the connected viewer. */
.device-page--desktop {
  --host-hit: max(44px, var(--interaction-height));
  min-width: 0;
  gap: var(--space-3);
}
.home-machine {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-3);
  padding-block: var(--space-2) var(--space-4);
  border-block-end: 1px solid var(--theme-main-border);
}
.home-layout, .home-feedback { display: contents; }
.home-machine__identity {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: var(--space-3);
  min-inline-size: 0;
}
.home-machine__symbol {
  display: grid;
  place-items: center;
  inline-size: 44px;
  block-size: 44px;
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-soft-background);
}
.home-machine__body { min-inline-size: 0; }
.home-machine h3 {
  margin: 0;
  font-size: var(--type-lg);
  line-height: 1.4;
  font-weight: 650;
  overflow-wrap: anywhere;
}
.home-machine p {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 2px 0 0;
  font-size: var(--type-base);
  line-height: 1.5;
  color: color-mix(in srgb, var(--theme-main-text) 78%, transparent);
}
.home-machine p i {
  inline-size: 7px; block-size: 7px; flex: none;
  border-radius: 50%;
  corner-shape: round; background: currentColor;
}
.home-machine p i.is-on { background: color-mix(in srgb, var(--green) 70%, var(--theme-main-text)); }
.home-machine__actions, .home-more__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.device-page--desktop :is(.home-primary, .home-more, .home-more__actions button, .home-pair button) {
  box-sizing: border-box;
  min-height: var(--host-hit);
  min-width: var(--host-hit);
}
.device-page--desktop .home-primary {
  padding-inline: var(--space-4);
  white-space: nowrap;
}
.device-page--desktop .home-primary.is-primary {
  color: var(--theme-control-text);
  background: var(--theme-control-solid);
  border-color: transparent;
}
.home-more {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  border: 0;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  padding: var(--space-2);
  color: color-mix(in srgb, var(--theme-main-text) 78%, transparent);
  background: transparent;
  font: inherit;
  font-size: var(--type-base);
  line-height: 1.4;
  cursor: pointer;
}
.home-more:hover, .home-more[aria-expanded='true'] {
  color: var(--theme-main-text);
  background: var(--theme-main-soft-background);
}
.home-more .is-open { transform: rotate(180deg); }
.device-page--desktop .home-pair {
  padding: var(--space-1) 0 0;
  background: transparent;
  border: 0;
  border-radius: 0;
}
.home-pair .pair-card {
  /* Size against both axes; reserve room for the complete copy row and page chrome. Very short
     windows can scroll instead of shrinking
     dense genuine tickets below the minimum scan size. */
  --invite-size: clamp(240px, calc(100dvh - 312px), 344px);
  width: min(100%, var(--invite-size));
  justify-self: center;
  gap: var(--space-2);
}
.home-pair .pair-card__qr, .home-pair .pair-card__code { width: 100%; }
.home-pair .pair-card__qr {
  /* The native generator already emits the standard four-module quiet zone. */
  padding: 0;
  overflow: hidden;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}
.home-pair .pair-card__code {
  grid-template-columns: minmax(0, 1fr) var(--host-hit);
  gap: var(--space-2);
}
.home-pair .pair-card__copy { width:var(--host-hit); padding:0; }
.home-pair .pair-card__ticket { min-height:var(--host-hit); }
.home-pair__title {
  justify-self: start;
  margin: 0 0 var(--space-1);
  font-size: var(--type-base);
  font-weight: 650;
  line-height: 1.5;
}
@container remote-desktop (max-width: 420px) {
  .home-machine, .home-machine__identity { column-gap: var(--space-2); }
  .home-machine__actions { gap: var(--space-1); }
  .device-page--desktop .home-primary { padding-inline: var(--space-3); }
}
@container remote-desktop (max-width: 480px) {
  .device-page--desktop:not(.device-page--bento) .home-machine:has(.home-primary) .home-machine__actions {
    grid-column: 1 / -1;
    padding-inline-start: calc(44px + var(--space-2));
  }
}
/* Local focus uses the surrounding ink, not the low-contrast accent token. */
.device-page--desktop :is(button, input):focus-visible {
  outline: var(--focus-ring-width) solid var(--theme-main-text);
  outline-offset: var(--focus-ring-offset);
}
.device-page--desktop .home-primary.is-primary:not(:disabled):hover { opacity: .9; }
.device-page--desktop .home-primary.is-primary:not(:disabled):active { opacity: .8; }
.device-page--desktop .home-more:not(:disabled):active {
  background: color-mix(in srgb, var(--theme-main-text) var(--alpha-active), transparent);
}
.home-pair .pair-card__input {
  background: var(--theme-main-background);
  color: var(--theme-main-text);
}
.home-pair .pair-card__ticket { font-family: var(--font-mono); }
@media (max-height: 600px) {
  .device-page--desktop { gap: var(--space-2); }
  .home-machine { padding-block: var(--space-1) var(--space-3); }
  .device-page--desktop .home-pair { padding-block-start: 0; }
  .home-pair__title { margin-block-end: 0; }
}
/* Selected A: one identity strip, one horizontal pairing card. No alternate product route. */
.pair-card__details { display: contents; }
.device-page--bento .home-layout { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-4); }
.device-page--bento .home-machine { display: grid; grid-template-columns: minmax(0, 1fr) auto; padding: var(--space-2) 0; gap: var(--space-3); border: 0; background: transparent; }
.device-page--bento .home-machine__identity { min-inline-size: 0; }
.device-page--bento .home-machine__symbol { background: transparent; }
.device-page--bento .home-machine h3 { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.device-page--bento .home-machine__actions { justify-content: flex-end; gap: var(--space-2); }
.device-page--bento .home-action__next { flex-basis: 100%; justify-content: flex-end; font-size: var(--type-sm); }
.device-page--bento .home-feedback { display: contents; }
.device-page--bento .home-feedback > * { min-inline-size: 0; }
.device-page--bento .home-layout > .home-pair { min-inline-size: 0; padding: var(--space-4); border: 1px solid var(--theme-main-border); border-radius: var(--radius-lg, 14px); corner-shape: var(--sunday-g2-corner, superellipse(2)); background: var(--theme-main-background); }
.device-page--bento .home-layout > .home-pair--quick { display: grid; gap: var(--space-3); padding: var(--space-5); }
.home-pair__head { display: flex; align-items: center; justify-content: space-between; min-inline-size: 0; gap: var(--space-2); }
.home-pair__head h4 { margin: 0; font-size: 20px; font-weight: 650; line-height: 1.4; }
.home-pair__head-actions { display: flex; margin-inline-start: auto; }
.home-pair__head .home-pair__close { padding: 0; }
.device-page--bento .home-pair__open { justify-content: space-between; inline-size: auto; min-inline-size: 0; padding-inline: var(--space-3); font-size: var(--type-base); color: var(--theme-main-text); text-align: start; }
.device-page--bento .home-layout > .home-pair--code { grid-template-columns: 336px minmax(0, 1fr); grid-template-rows: auto minmax(128px, 1fr) auto; min-block-size: 336px; gap: 0; padding: 0; }
.home-pair--code .home-pair__head { grid-column: 2; grid-row: 1; margin: 28px 32px 0; min-block-size: 44px; }
.home-pair--code .pair-card { display: contents; }
.home-pair--code .pair-card__qr { grid-column: 1; grid-row: 1 / 4; align-self: stretch; display: grid; place-items: center; box-sizing: border-box; inline-size: 100%; min-inline-size: 0; padding: 28px; border-inline-end: 1px solid var(--theme-main-border); border-radius: 0; border-start-start-radius: calc(var(--radius-lg, 14px) - 1px); corner-start-start-shape: var(--sunday-g2-corner, superellipse(2)); border-end-start-radius: calc(var(--radius-lg, 14px) - 1px); corner-end-start-shape: var(--sunday-g2-corner, superellipse(2)); }
.home-pair--code .pair-card__qr :deep(svg) { display: block; inline-size: 280px; max-inline-size: 100%; block-size: auto; }
.home-pair--code .pair-card__hint { grid-column: 1; grid-row: 1 / 4; align-self: center; margin: var(--space-4); text-align: center; }
.home-pair--code .pair-card__details { display: block; grid-column: 2; grid-row: 2; align-self: center; min-inline-size: 0; margin: 16px 32px; }
.home-pair--code .pair-card__label { display: block; margin-block-end: var(--space-1); font-size: var(--type-sm); line-height: 1.5; color: color-mix(in srgb, var(--theme-main-text) 64%, transparent); }
.home-pair--code .pair-card__code { grid-template-columns: minmax(0, 1fr) var(--host-hit); inline-size: 100%; gap: var(--space-3); padding-block-end: var(--space-1); border-block-end: 1px solid var(--theme-main-border); }
.home-pair--code .pair-card__ticket { min-inline-size: 0; padding: 0; border: 0; background: transparent; }
.home-pair--code .pair-card__copy { border: 0; background: transparent; border-radius: var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.home-pair--code .pair-card__copy:hover { background: var(--theme-main-soft-background); }
.home-pair--code .pair-card__input { padding-inline: 0; }
.home-pair--code .home-pair__open { grid-column: 2; grid-row: 3; margin: 0 20px 24px; }
.device-page--bento .desktop-pairing__request { min-inline-size: 0; padding: 0; border: 0; background: transparent; }
.device-page--bento .desktop-pairing__permission { display: flex; align-items: center; min-block-size: var(--host-hit); gap: var(--space-2); overflow-wrap: anywhere; }
@container remote-desktop (max-width: 800px) {
  .device-page--bento .home-layout > .home-pair--code { grid-template-columns: 296px minmax(0, 1fr); min-block-size: 296px; }
  .home-pair--code .pair-card__qr { padding: 18px; }
  .home-pair--code .pair-card__qr :deep(svg) { inline-size: 260px; }
  .home-pair--code .home-pair__head { margin-inline: 24px; margin-block-start: 20px; }
  .home-pair--code .pair-card__details { margin-inline: 24px; }
  .home-pair--code .home-pair__open { margin-inline: 12px; margin-block-end: 16px; }
}
@container remote-desktop (max-width: 620px) {
  .device-page--bento .home-layout { gap: var(--space-3); }
  .device-page--bento .home-machine { gap: var(--space-2); }
  .device-page--bento .home-machine:has(.home-primary) { grid-template-columns: minmax(0, 1fr); }
  .device-page--bento .home-machine:has(.home-primary) .home-machine__actions { justify-content: flex-start; padding-inline-start: 52px; }
  .device-page--bento .home-action__next { justify-content: flex-start; }
  .device-page--bento .home-layout > .home-pair--code { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto auto auto auto; min-block-size: 0; }
  .home-pair--code .home-pair__head { grid-column: 1; grid-row: 1; margin: 12px 20px 0; min-block-size: 28px; }
  .home-pair__head h4 { font-size: 18px; }
  .home-pair--code .pair-card__qr { grid-column: 1; grid-row: 2; padding: 8px 0; border: 0; border-radius: 0; justify-self: center; inline-size: 240px; max-inline-size: calc(100% - 24px); }
  .home-pair--code .pair-card__qr :deep(svg) { inline-size: 240px; }
  .home-pair--code .pair-card__hint { grid-column: 1; grid-row: 2; min-block-size: 80px; }
  .home-pair--code .pair-card__details { grid-column: 1; grid-row: 3; margin: 0 20px; }
  .home-pair--code .pair-card__label { display: none; }
  .home-pair--code .home-pair__open { grid-column: 1; grid-row: 4; margin: 8px 8px 12px; }
}
@media (max-height: 600px) {
  .device-page--bento .home-layout { gap: var(--space-2); }
  .device-page--bento .home-machine { padding-block: 0; }
}
/* A: unchanged QR column; wallpaper, complete code, original settings route. */
.home-pair--code { position: relative; }
.device-page--bento .home-layout:has(> .home-pair--code) { row-gap: 10px; }
@media (max-height: 600px) {
  .device-page--bento .home-layout:has(> .home-pair--code) { row-gap: var(--space-2); }
}
.home-pair--code .home-pair__head { position: absolute; z-index: 1; inset-block-start: 8px; inset-inline-end: 8px; margin: 0; min-block-size: 0; }
.home-pair__sr-title { position: absolute; inline-size: 1px; block-size: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.home-pair--code .home-pair__close { background: var(--theme-main-background); }
.device-page--bento .home-layout > .home-pair--code { grid-template-rows: minmax(0, 1fr) auto auto; min-block-size: 304px; }
.home-pair--code .pair-card__qr { aspect-ratio: auto; padding-block: 12px; }
.home-pair--code .pair-card__wallpaper { grid-column: 2; grid-row: 1; margin: 16px 18px 8px; min-inline-size: 0; min-block-size: 0; block-size: 168px; border-radius: var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); overflow: hidden; background: var(--theme-main-soft-background); }
.pair-card__wallpaper img { display: block; inline-size: 100%; block-size: 100%; object-fit: cover; }
.pair-card__wallpaper-empty { display: flex; align-items: center; justify-content: center; flex-direction: column; gap: var(--space-2); block-size: 100%; color: color-mix(in srgb, var(--theme-main-text) 70%, transparent); font-size: var(--type-sm); }
.home-pair--code .pair-card__details { grid-row: 2; align-self: stretch; margin: 0 18px; }
.home-pair--code .pair-card__code { gap: var(--space-2); padding-block-end: 2px; }
.home-pair--code .home-pair__open { grid-row: 3; margin: 2px 6px 10px; }
@container remote-desktop (max-width: 800px) {
  .device-page--bento .home-layout > .home-pair--code { min-block-size: 280px; }
  .home-pair--code .pair-card__qr { padding-block: 10px; }
  .home-pair--code .pair-card__wallpaper { margin: 14px 16px 7px; block-size: 144px; }
  .home-pair--code .pair-card__details { margin-inline: 16px; }
  .home-pair--code .home-pair__open { margin: 2px 4px 8px; }
}
@container remote-desktop (max-width: 620px) {
  .device-page--bento .home-layout > .home-pair--code { grid-template-rows: auto auto auto auto; min-block-size: 0; }
  .home-pair--code .pair-card__qr { aspect-ratio: 1; }
  .home-pair--code .pair-card__qr, .home-pair--code .pair-card__hint { grid-row: 1; padding-block: 4px; }
  .home-pair--code .pair-card__wallpaper { grid-column: 1; grid-row: 2; block-size: 96px; margin: 4px 16px 6px; }
  .home-pair--code .pair-card__details { grid-column: 1; grid-row: 3; margin-inline: 16px; }
  .home-pair--code .home-pair__open { grid-column: 1; grid-row: 4; margin: 2px 4px 6px; }
  @media (max-height: 600px) {
    .home-pair--code .pair-card__wallpaper { block-size: max(28px, calc(100dvh - 495px)); max-block-size: 64px; margin-block-end: 3px; }
    .pair-card__wallpaper-empty { flex-direction: row; gap: var(--space-2); }
  }
}
.device-cards__hosting {
  display:flex; flex-wrap:wrap; align-items:center; gap:0 24px; margin:0 4px 10px; min-width:0;
}
.device-cards__hosting .sunday-switch {
  --sunday-signal:var(--device-accent); --sunday-signal-ink:#fff;
  gap:10px; min-height:40px; max-width:100%; font-size:14px;
}
.device-cards__hosting :deep(.sunday-switch__label) { min-width:0; white-space:normal; overflow-wrap:anywhere; margin:0; }
.device-cards__hosting :deep(.sunday-switch__track) { border-radius:20px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.device-cards__hosting :deep(.sunday-switch__thumb) { border-radius:50%; corner-shape: round; }
.device-cards__hosting .device-page__toggle {
  margin:0; min-height:40px; color:color-mix(in srgb,currentColor 78%,transparent); font-size:13px;
}
.device-cards__extra { display:flex; flex-wrap:wrap; align-items:center; gap:6px; }
.device-cards__extra .device-page__toggle { margin:0; padding:0 8px; min-height:44px; }
/* Personal-center navigation belongs to the parent surface. */
.device-page[data-inline-subpage="decision"] > :not(.sunday-app-dialog){display:none!important}
.device-page[data-inline-subpage="pairing"] > :not(.device-cards){display:none!important}
.device-page[data-inline-subpage="pairing"] .device-cards > :not(.is-inline-pairing){display:none!important}
.device-page .is-inline-pairing{position:static!important;inset:auto!important;display:block;margin:0!important;padding:0!important;border:0!important;background:transparent!important;box-shadow:none!important;width:100%!important;max-width:none!important;max-height:none!important}
.device-page[data-inline-subpage="files"] > :not(.device-cards){display:none!important}
.device-page[data-inline-subpage="files"] .device-cards > :not(.is-inline-transfer){display:none!important}
/* Reuse the pairing flow, but remove its separate sheet treatment in the center. */
.device-page .is-inline-pairing :deep(.sunrise){background:transparent;box-shadow:none;padding:0;border:0;min-height:0;}
.device-page .is-inline-pairing :deep(.hero img){max-height:180px;object-fit:contain;}
.device-page .is-inline-pairing :deep(.hero h3){font-size:21px;}
</style>
