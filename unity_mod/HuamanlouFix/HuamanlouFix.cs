using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using BepInEx;
using BepInEx.Configuration;
using BepInEx.Logging;
using HarmonyLib;
using UnityEngine;
using UnityEngine.UI;

namespace HuamanlouFix
{
    [BepInPlugin("com.user.huamanlou.fix", "Huamanlou Vietnamese Font & Name Fix", "1.1.0")]
    public class HuamanlouFixPlugin : BaseUnityPlugin
    {
        private class ReplacementRule
        {
            public Regex Pattern;
            public string Replacement;
        }

        private static ManualLogSource _log;
        private static ConfigEntry<bool> _enableFontFix;
        private static ConfigEntry<string> _fontMode;
        private static ConfigEntry<string> _fontName;
        private static ConfigEntry<bool> _enableTextReplacements;
        private static ConfigEntry<string> _replacementsFile;
        private static ConfigEntry<string> _replacementsFileVi;
        private static ConfigEntry<bool> _redirectVnSubtitles;
        private static ConfigEntry<string> _customVnSubFolder;

        private static Font _customFont;
        private static bool _fontCreationAttempted;
        private static bool _loggedSubtitleRedirect;
        private static bool _checkedCustomVnDir;
        private static bool _customVnDirExists;

        private static readonly List<ReplacementRule> _rulesEn = new List<ReplacementRule>();
        private static readonly List<ReplacementRule> _rulesVi = new List<ReplacementRule>();

        private static Type _lmType;
        private static MethodInfo _lmGetInstance;
        private static MethodInfo _lmGetCurLanguage;
        private static FieldInfo _subtitlesTextField;

        private Harmony _harmony;

        private void Awake()
        {
            _log = Logger;

            _enableFontFix = Config.Bind(
                "Font",
                "EnableFontFix",
                true,
                "Replace missing-glyph Chinese fonts with a clean Vietnamese-capable OS font."
            );
            _fontMode = Config.Bind(
                "Font",
                "FontMode",
                "Vietnamese",
                "Vietnamese = apply when game language is Vietnamese or text has Vietnamese diacritics; Always = apply to all languages; Off = disable."
            );
            _fontName = Config.Bind(
                "Font",
                "FontName",
                "Palatino Linotype",
                "Windows OS font name. Recommended Vietnamese-complete fonts: Palatino Linotype, Cambria, Constantia, Segoe UI, Times New Roman. Avoid Georgia (missing Vietnamese glyphs)."
            );
            _enableTextReplacements = Config.Bind(
                "Text",
                "EnableTextReplacements",
                true,
                "Replace mistranslated names/phrases in UI and subtitles."
            );
            _replacementsFile = Config.Bind(
                "Text",
                "ReplacementsFile",
                "HuamanlouFix_Replacements.txt",
                "English-mode replacement rules filename inside BepInEx/config/."
            );
            _replacementsFileVi = Config.Bind(
                "Text",
                "ReplacementsFileVi",
                "HuamanlouFix_Replacements_vi.txt",
                "Vietnamese-mode UI/name replacement rules filename inside BepInEx/config/ (converts Pinyin names on UI & dialogue options into Hán-Việt)."
            );
            _redirectVnSubtitles = Config.Bind(
                "Subtitles",
                "RedirectVnSubtitlesToCustom",
                true,
                "When game language is Vietnamese (vn), redirect video subtitles from Str/vn/ to StreamingAssets/Str/<CustomVnSubFolder>/."
            );
            _customVnSubFolder = Config.Bind(
                "Subtitles",
                "CustomVnSubFolder",
                "vi_custom",
                "Subfolder name inside StreamingAssets/Str/ holding custom Vietnamese .srt subtitles."
            );

            LoadRulesFromFile(_replacementsFile.Value, _rulesEn);
            LoadRulesFromFile(_replacementsFileVi.Value, _rulesVi);

            _harmony = new Harmony("com.user.huamanlou.fix");
            ApplyAllPatches();

            _log.LogInfo(
                "HuamanlouFix 1.1.0 initialized. FontMode=" + _fontMode.Value +
                ", FontName=" + _fontName.Value +
                ", RedirectVnSub=" + _redirectVnSubtitles.Value +
                " (" + _customVnSubFolder.Value + ")" +
                ", RulesEN=" + _rulesEn.Count +
                ", RulesVI=" + _rulesVi.Count
            );
        }

        private void OnDestroy()
        {
            if (_harmony != null)
            {
                _harmony.UnpatchSelf();
            }
        }

        private void ApplyAllPatches()
        {
            TryPatch(
                AccessTools.PropertySetter(typeof(Text), "text"),
                new HarmonyMethod(typeof(HuamanlouFixPlugin), "Text_set_text_Prefix"),
                null,
                "Text.set_text"
            );

            TryPatch(
                AccessTools.PropertySetter(typeof(Text), "font"),
                new HarmonyMethod(typeof(HuamanlouFixPlugin), "Text_set_font_Prefix"),
                null,
                "Text.set_font"
            );

            TryPatch(
                AccessTools.Method(typeof(Text), "OnEnable"),
                null,
                new HarmonyMethod(typeof(HuamanlouFixPlugin), "Text_OnEnable_Postfix"),
                "Text.OnEnable"
            );

            _lmType = AccessTools.TypeByName("LuaFramework.LanguageManager");
            if (_lmType != null)
            {
                _lmGetInstance = AccessTools.Method(_lmType, "get_Instance");
                _lmGetCurLanguage = AccessTools.Method(_lmType, "get_CurLanguage");

                TryPatch(
                    AccessTools.Method(_lmType, "GetCurrentFont"),
                    null,
                    new HarmonyMethod(typeof(HuamanlouFixPlugin), "LanguageManager_GetCurrentFont_Postfix"),
                    "LanguageManager.GetCurrentFont"
                );

                TryPatch(
                    AccessTools.Method(_lmType, "GetFont"),
                    null,
                    new HarmonyMethod(typeof(HuamanlouFixPlugin), "LanguageManager_GetFont_Postfix"),
                    "LanguageManager.GetFont"
                );

                TryPatch(
                    AccessTools.Method(_lmType, "SetLanguage"),
                    null,
                    new HarmonyMethod(typeof(HuamanlouFixPlugin), "LanguageManager_LanguageChanged_Postfix"),
                    "LanguageManager.SetLanguage"
                );

                TryPatch(
                    AccessTools.Method(_lmType, "ChangeLanguage"),
                    null,
                    new HarmonyMethod(typeof(HuamanlouFixPlugin), "LanguageManager_LanguageChanged_Postfix"),
                    "LanguageManager.ChangeLanguage"
                );
            }
            else
            {
                _log.LogWarning("LuaFramework.LanguageManager type not found; skipping LanguageManager patches.");
            }

            Type autoSubType = AccessTools.TypeByName("AutoLoadSubtitle");
            if (autoSubType != null)
            {
                TryPatch(
                    AccessTools.Method(autoSubType, "PlayVideoWithSubtitle"),
                    new HarmonyMethod(typeof(HuamanlouFixPlugin), "AutoLoadSubtitle_PlayVideoWithSubtitle_Prefix"),
                    null,
                    "AutoLoadSubtitle.PlayVideoWithSubtitle"
                );
            }
            else
            {
                _log.LogWarning("AutoLoadSubtitle type not found; skipping VN subtitle redirect patch.");
            }

            Type subType = AccessTools.TypeByName("RenderHeads.Media.AVProVideo.SubtitlesUGUI");
            if (subType != null)
            {
                _subtitlesTextField = AccessTools.Field(subType, "_text");
                TryPatch(
                    AccessTools.Method(subType, "SetText"),
                    new HarmonyMethod(typeof(HuamanlouFixPlugin), "SubtitlesUGUI_SetText_Prefix"),
                    null,
                    "SubtitlesUGUI.SetText"
                );
            }
            else
            {
                _log.LogWarning("RenderHeads.Media.AVProVideo.SubtitlesUGUI type not found; skipping subtitle patch.");
            }
        }

        private void TryPatch(MethodBase target, HarmonyMethod prefix, HarmonyMethod postfix, string label)
        {
            if (target == null)
            {
                _log.LogWarning("Patch target not found: " + label);
                return;
            }

            try
            {
                _harmony.Patch(target, prefix, postfix, null, null, null);
                _log.LogInfo("Patched " + label);
            }
            catch (Exception ex)
            {
                _log.LogError("Failed to patch " + label + ": " + ex);
            }
        }

        private static void LoadRulesFromFile(string fileName, List<ReplacementRule> targetList)
        {
            targetList.Clear();
            try
            {
                if (string.IsNullOrEmpty(fileName))
                {
                    return;
                }

                string path = Path.IsPathRooted(fileName)
                    ? fileName
                    : Path.Combine(Paths.ConfigPath, fileName);

                if (!File.Exists(path))
                {
                    _log.LogWarning("Replacements file not found: " + path);
                    return;
                }

                string[] lines = File.ReadAllLines(path, Encoding.UTF8);
                for (int i = 0; i < lines.Length; i++)
                {
                    string raw = lines[i];
                    if (string.IsNullOrEmpty(raw))
                    {
                        continue;
                    }

                    string trimmed = raw.Trim();
                    if (trimmed.Length == 0 || trimmed.StartsWith("#"))
                    {
                        continue;
                    }

                    int eqIdx = raw.IndexOf('=');
                    if (eqIdx <= 0)
                    {
                        continue;
                    }

                    string left = raw.Substring(0, eqIdx);
                    string right = raw.Substring(eqIdx + 1).TrimEnd('\r');

                    bool isRegex = false;
                    RegexOptions options = RegexOptions.Compiled | RegexOptions.CultureInvariant;
                    string patternText = left;

                    if (left.StartsWith("rei:"))
                    {
                        isRegex = true;
                        options |= RegexOptions.IgnoreCase;
                        patternText = left.Substring(4);
                    }
                    else if (left.StartsWith("re:"))
                    {
                        isRegex = true;
                        patternText = left.Substring(3);
                    }
                    else if (left.StartsWith("ci:"))
                    {
                        options |= RegexOptions.IgnoreCase;
                        patternText = Regex.Escape(left.Substring(3));
                    }
                    else
                    {
                        patternText = Regex.Escape(left);
                    }

                    if (string.IsNullOrEmpty(patternText))
                    {
                        continue;
                    }

                    try
                    {
                        ReplacementRule rule = new ReplacementRule();
                        rule.Pattern = new Regex(patternText, options);
                        rule.Replacement = isRegex ? right : right.Replace("$", "$$");
                        targetList.Add(rule);
                    }
                    catch (Exception ex)
                    {
                        _log.LogWarning("Invalid replacement rule in " + fileName + " line " + (i + 1) + ": " + ex.Message);
                    }
                }
            }
            catch (Exception ex)
            {
                _log.LogError("Error loading replacements (" + fileName + "): " + ex);
            }
        }

        private static string ApplyReplacements(string input)
        {
            if (!_enableTextReplacements.Value || string.IsNullOrEmpty(input))
            {
                return input;
            }

            List<ReplacementRule> activeRules = IsCurrentLanguageVietnamese() ? _rulesVi : _rulesEn;
            if (activeRules.Count == 0)
            {
                return input;
            }

            string result = input;
            for (int i = 0; i < activeRules.Count; i++)
            {
                ReplacementRule rule = activeRules[i];
                result = rule.Pattern.Replace(result, rule.Replacement);
            }
            return result;
        }

        private static bool CustomVnSubtitleDirAvailable()
        {
            if (!_checkedCustomVnDir)
            {
                _checkedCustomVnDir = true;
                try
                {
                    string folder = _customVnSubFolder.Value != null ? _customVnSubFolder.Value.Trim() : "";
                    if (!string.IsNullOrEmpty(folder))
                    {
                        string fullPath = Path.Combine(Path.Combine(Application.streamingAssetsPath, "Str"), folder);
                        _customVnDirExists = Directory.Exists(fullPath);
                        _log.LogInfo("Custom VN subtitle dir check: " + fullPath + " -> exists=" + _customVnDirExists);
                    }
                }
                catch (Exception ex)
                {
                    _log.LogWarning("Custom VN subtitle dir check failed: " + ex.Message);
                    _customVnDirExists = false;
                }
            }
            return _customVnDirExists;
        }

        private static Font GetCustomFont()
        {
            if (_customFont != null)
            {
                return _customFont;
            }

            if (_fontCreationAttempted)
            {
                return null;
            }

            _fontCreationAttempted = true;
            try
            {
                List<string> candidates = new List<string>();
                string configured = _fontName.Value;
                if (!string.IsNullOrEmpty(configured))
                {
                    candidates.Add(configured.Trim());
                }

                string[] fallbacks = new string[]
                {
                    "Palatino Linotype",
                    "Cambria",
                    "Segoe UI",
                    "Times New Roman",
                    "Arial"
                };

                for (int i = 0; i < fallbacks.Length; i++)
                {
                    if (!candidates.Contains(fallbacks[i]))
                    {
                        candidates.Add(fallbacks[i]);
                    }
                }

                _customFont = Font.CreateDynamicFontFromOSFont(candidates.ToArray(), 32);
                if (_customFont != null)
                {
                    _customFont.hideFlags = HideFlags.HideAndDontSave;
                    _log.LogInfo("Created dynamic OS font: " + _customFont.name);
                }
                else
                {
                    _log.LogWarning("Font.CreateDynamicFontFromOSFont returned null.");
                }
            }
            catch (Exception ex)
            {
                _log.LogError("Failed to create dynamic OS font: " + ex);
            }

            return _customFont;
        }

        private static bool IsVietnameseLanguageObj(object langObj)
        {
            if (langObj == null)
            {
                return false;
            }

            string s = langObj.ToString().Trim().ToLowerInvariant();
            return s.Contains("viet") || s == "vn" || s == "vi";
        }

        private static bool ContainsVietnamese(string s)
        {
            if (string.IsNullOrEmpty(s))
            {
                return false;
            }

            for (int i = 0; i < s.Length; i++)
            {
                char c = s[i];
                if (c == '\u0110' || c == '\u0111' ||
                    c == '\u0102' || c == '\u0103' ||
                    c == '\u01A0' || c == '\u01A1' ||
                    c == '\u01AF' || c == '\u01B0' ||
                    (c >= '\u1EA0' && c <= '\u1EF9'))
                {
                    return true;
                }
            }

            return false;
        }

        private static object GetCurrentLanguageObj()
        {
            if (_lmGetInstance == null || _lmGetCurLanguage == null)
            {
                return null;
            }

            try
            {
                object instance = _lmGetInstance.Invoke(null, null);
                if (instance == null)
                {
                    return null;
                }

                return _lmGetCurLanguage.Invoke(instance, null);
            }
            catch
            {
                return null;
            }
        }

        private static bool IsCurrentLanguageVietnamese()
        {
            return IsVietnameseLanguageObj(GetCurrentLanguageObj());
        }

        private static bool ShouldApplyCustomFont(string text)
        {
            if (!_enableFontFix.Value)
            {
                return false;
            }

            string mode = _fontMode.Value != null ? _fontMode.Value.Trim().ToLowerInvariant() : "vietnamese";
            if (mode == "off" || mode == "false" || mode == "disabled")
            {
                return false;
            }

            if (mode == "always" || mode == "all")
            {
                return true;
            }

            return IsCurrentLanguageVietnamese() || ContainsVietnamese(text);
        }

        public static void AutoLoadSubtitle_PlayVideoWithSubtitle_Prefix(ref string __3)
        {
            if (!_redirectVnSubtitles.Value)
            {
                return;
            }

            bool isVnCall = IsVietnameseLanguageObj(__3) || (string.IsNullOrEmpty(__3) && IsCurrentLanguageVietnamese());
            if (!isVnCall)
            {
                return;
            }

            if (CustomVnSubtitleDirAvailable())
            {
                string folder = _customVnSubFolder.Value.Trim();
                __3 = folder;
                if (!_loggedSubtitleRedirect)
                {
                    _loggedSubtitleRedirect = true;
                    _log.LogInfo("Redirected VN video subtitles: vn -> " + folder);
                }
            }
        }

        public static void Text_set_text_Prefix(Text __instance, ref string __0)
        {
            __0 = ApplyReplacements(__0);

            if (__instance != null && ShouldApplyCustomFont(__0))
            {
                Font custom = GetCustomFont();
                if (custom != null && __instance.font != custom)
                {
                    __instance.font = custom;
                }
            }
        }

        public static void Text_set_font_Prefix(Text __instance, ref Font __0)
        {
            if (__instance == null || __0 == null)
            {
                return;
            }

            string currentText = null;
            try
            {
                currentText = __instance.text;
            }
            catch
            {
            }

            if (ShouldApplyCustomFont(currentText))
            {
                Font custom = GetCustomFont();
                if (custom != null && __0 != custom)
                {
                    __0 = custom;
                }
            }
        }

        public static void Text_OnEnable_Postfix(object __instance)
        {
            Text textComp = __instance as Text;
            if (textComp == null)
            {
                return;
            }

            string currentText = null;
            try
            {
                currentText = textComp.text;
                if (!string.IsNullOrEmpty(currentText))
                {
                    string replaced = ApplyReplacements(currentText);
                    if (replaced != currentText)
                    {
                        textComp.text = replaced;
                        currentText = replaced;
                    }
                }
            }
            catch
            {
            }

            if (ShouldApplyCustomFont(currentText))
            {
                Font custom = GetCustomFont();
                if (custom != null && textComp.font != custom)
                {
                    textComp.font = custom;
                }
            }
        }

        public static void LanguageManager_GetCurrentFont_Postfix(ref Font __result)
        {
            if (ShouldApplyCustomFont(null))
            {
                Font custom = GetCustomFont();
                if (custom != null)
                {
                    __result = custom;
                }
            }
        }

        public static void LanguageManager_GetFont_Postfix(object __0, ref Font __result)
        {
            if (!_enableFontFix.Value)
            {
                return;
            }

            string mode = _fontMode.Value != null ? _fontMode.Value.Trim().ToLowerInvariant() : "vietnamese";
            if (mode == "off" || mode == "false" || mode == "disabled")
            {
                return;
            }

            bool apply = (mode == "always" || mode == "all") || IsVietnameseLanguageObj(__0);
            if (apply)
            {
                Font custom = GetCustomFont();
                if (custom != null)
                {
                    __result = custom;
                }
            }
        }

        public static void LanguageManager_LanguageChanged_Postfix()
        {
            object curLang = GetCurrentLanguageObj();
            _log.LogInfo("Language changed: " + (curLang != null ? curLang.ToString() : "null"));

            bool applyFont = ShouldApplyCustomFont(null);
            Font custom = applyFont ? GetCustomFont() : null;

            try
            {
                Text[] allTexts = UnityEngine.Object.FindObjectsOfType<Text>();
                for (int i = 0; i < allTexts.Length; i++)
                {
                    Text t = allTexts[i];
                    if (t == null)
                    {
                        continue;
                    }
                    if (!string.IsNullOrEmpty(t.text))
                    {
                        string replaced = ApplyReplacements(t.text);
                        if (replaced != t.text)
                        {
                            t.text = replaced;
                        }
                    }
                    if (custom != null && t.font != custom)
                    {
                        t.font = custom;
                    }
                }
            }
            catch (Exception ex)
            {
                _log.LogWarning("Error refreshing scene Text components: " + ex.Message);
            }
        }

        public static void SubtitlesUGUI_SetText_Prefix(object __instance, ref string __0)
        {
            __0 = ApplyReplacements(__0);

            if (__instance == null || _subtitlesTextField == null)
            {
                return;
            }

            if (ShouldApplyCustomFont(__0))
            {
                try
                {
                    Text textComp = _subtitlesTextField.GetValue(__instance) as Text;
                    if (textComp != null)
                    {
                        Font custom = GetCustomFont();
                        if (custom != null && textComp.font != custom)
                        {
                            textComp.font = custom;
                        }
                    }
                }
                catch (Exception ex)
                {
                    _log.LogWarning("SubtitlesUGUI font patch error: " + ex.Message);
                }
            }
        }
    }
}
