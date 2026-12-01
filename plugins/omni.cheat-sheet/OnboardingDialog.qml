pragma ComponentBehavior: Bound
import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "I18n.js" as I18n

// 首次上手指南弹窗（附带硬件推荐与一键切换模式）
BorderSurface {
  id: guideCard
  property string currentLang: "zh"
  property var guideSteps: []
  property var fixedRows: []
  property string recommendedMode: ""
  property var platformPref: ({})
  property bool stateKnown: false
  property string activeMode: "omarchy"
  property string switchingMode: ""
  property string switchError: ""
  property real cornerRadius: Style.cornerRadius
  property string fontFamily: Style.font.menuFamily

  signal modeSelected(string modeId)
  signal openSettingsRequested()
  signal dismissed()

  function t(text) { return I18n.t(text, guideCard.currentLang) }

  width: Math.min((parent ? parent.width : Style.space(640)) - Style.space(48), Style.space(560))
  height: guideCol.implicitHeight + Style.spacing.popupPadding * 2
  radius: guideCard.cornerRadius
  color: Commons.Color.popups.background
  borderSpec: Border.localOrSurfaceSpec("popups", "border", Commons.Color.accent, Commons.Color.popups.border, Math.max(1, Style.space(2)))
  padding: Style.spacing.popupPadding

  MouseArea { anchors.fill: parent; onClicked: {} }

  Column {
    id: guideCol
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: parent.top
    anchors.margins: Style.spacing.popupPadding
    spacing: Style.space(12)

    Text {
      textFormat: Text.PlainText
      text: guideCard.t("上手指南")
      color: Commons.Color.foreground
      font.family: guideCard.fontFamily
      font.pixelSize: Style.font.heading
    }

    Repeater {
      model: guideCard.guideSteps

      delegate: Row {
        id: step
        required property var modelData
        required property int index
        width: guideCol.width
        spacing: Style.space(10)

        Text {
          id: stepNo
          textFormat: Text.PlainText
          text: String(step.index + 1)
          color: Commons.Color.accent
          font.family: guideCard.fontFamily
          font.pixelSize: Style.font.subtitle
        }

        Column {
          width: step.width - stepNo.width - step.spacing
          spacing: Style.space(4)

          Text {
            textFormat: Text.PlainText
            text: step.modelData.title
            color: Commons.Color.foreground
            font.family: guideCard.fontFamily
            font.pixelSize: Style.font.body
            font.weight: Font.Medium
          }

          Text {
            width: parent.width
            textFormat: Text.PlainText
            text: step.modelData.body
            color: Commons.Color.muted
            font.family: guideCard.fontFamily
            font.pixelSize: Style.font.body
            wrapMode: Text.Wrap
          }

          Text {
            visible: step.index === 0 && guideCard.recommendedMode !== ""
            width: parent.width
            textFormat: Text.PlainText
            text: guideCard.currentLang === "en"
              ? ("Guessed from device (" + String((guideCard.platformPref && guideCard.platformPref.vendor) || "PC") + "): " + (guideCard.recommendedMode === "mac" ? "macOS" : "Windows 11"))
              : ("按设备推测：" + String((guideCard.platformPref && guideCard.platformPref.reason) || (guideCard.recommendedMode === "mac" ? "macOS" : "Windows 11")))
            color: Commons.Color.accent
            font.family: guideCard.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.Wrap
          }

          Flow {
            visible: step.index === 0
            width: parent.width
            spacing: Style.space(6)

            Repeater {
              model: [
                { id: "windows", label: "Windows 11" },
                { id: "mac", label: "macOS" },
                { id: "omarchy", label: guideCard.t("Omarchy 原生") }
              ]

              delegate: Button {
                id: modePickBtn
                required property var modelData
                readonly property bool isCurrent: guideCard.stateKnown && guideCard.activeMode === modelData.id
                readonly property bool isRecommended: guideCard.recommendedMode === modelData.id
                readonly property bool isBusy: guideCard.switchingMode === modelData.id
                text: isBusy
                  ? (modelData.label + "…")
                  : (isRecommended ? (modelData.label + " · " + guideCard.t("推荐")) : modelData.label)
                bordered: true
                selected: isCurrent
                foreground: Commons.Color.foreground
                accent: Commons.Color.accent
                fontFamily: guideCard.fontFamily
                fontSize: Style.font.bodySmall
                onClicked: guideCard.modeSelected(modePickBtn.modelData.id)
              }
            }
          }

          Text {
            visible: step.index === 0 && guideCard.switchError !== ""
            width: parent.width
            textFormat: Text.PlainText
            text: guideCard.switchError
            color: Commons.Color.warning
            font.family: guideCard.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.Wrap
          }

          Repeater {
            model: step.index === 1 ? guideCard.fixedRows : []

            delegate: Text {
              required property var modelData
              textFormat: Text.PlainText
              text: modelData.combo + "　" + modelData.name
              color: Commons.Color.foreground
              font.family: guideCard.fontFamily
              font.pixelSize: Style.font.body
            }
          }

          Text {
            visible: step.index === 1 && guideCard.fixedRows.length === 0
            textFormat: Text.PlainText
            text: guideCard.currentLang === "en" ? "Currently unavailable, view under 'OmniPal Fixed Shortcuts' category." : "暂时读不到，可以在速查表的「OmniPal 固定入口」分组里查看。"
            color: Commons.Color.muted
            font.family: guideCard.fontFamily
            font.pixelSize: Style.font.body
          }
        }
      }
    }

    Item {
      width: guideCol.width
      height: guideButtons.implicitHeight

      Text {
        anchors.left: parent.left
        anchors.right: guideButtons.left
        anchors.rightMargin: Style.space(8)
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        text: guideCard.currentLang === "en" ? "Press G inside the cheat sheet, or reopen via Omarchy Menu Setup -> Keybinding Profile -> Onboarding Guide" : "在速查表内按 G，或在 Omarchy 菜单 Setup → 快捷键模式 → 上手指南 重新打开"
        color: Commons.Color.muted
        font.family: guideCard.fontFamily
        font.pixelSize: Style.font.body
        wrapMode: Text.Wrap
      }

      Row {
        id: guideButtons
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(6)

        Button {
          text: guideCard.t("打开设置")
          bordered: true
          foreground: Commons.Color.foreground
          accent: Commons.Color.accent
          fontFamily: guideCard.fontFamily
          fontSize: Style.font.body
          onClicked: guideCard.openSettingsRequested()
        }

        Button {
          text: guideCard.t("知道了")
          bordered: true
          selected: true
          foreground: Commons.Color.foreground
          accent: Commons.Color.accent
          fontFamily: guideCard.fontFamily
          fontSize: Style.font.body
          onClicked: guideCard.dismissed()
        }
      }
    }
  }
}
