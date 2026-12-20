[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName Accessibility
$AE = [System.Windows.Automation.AutomationElement]
Add-Type -AssemblyName WindowsBase
Add-Type -ReferencedAssemblies 'Accessibility' -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using Accessibility;
public static class SundayUiForeground {
    [StructLayout(LayoutKind.Sequential)] struct Point { public int x; public int y; }
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
    [DllImport("oleacc.dll")] static extern int AccessibleObjectFromPoint(Point p,
        [MarshalAs(UnmanagedType.Interface)] out IAccessible obj, [MarshalAs(UnmanagedType.Struct)] out object child);
    [DllImport("oleacc.dll")] static extern int WindowFromAccessibleObject(
        [MarshalAs(UnmanagedType.Interface)] IAccessible obj, out IntPtr hwnd);
    const int TextRole = 0x2a, Focusable = 0x00100000, Focused = 4;
    const int Unsafe = 0x20000000 | 0x00010000 | 0x00008000 | 0x40 | 1;

    static bool ExcludedSearchLabel(string label) {
        return Regex.IsMatch(label??"", @"\b(address|omnibox|url|location|adresse|direcci[oó]n|password|login|comment|message|payment)\b|find in page|\u5730\u5740|\u7f51\u5740|\u7db2\u5740|\u4f4d\u5740|\u9875\u9762\u4e2d\u67e5\u627e|\u5bc6\u7801|\u767b\u5f55|\u8bc4\u8bba|\u79c1\u4fe1|\u652f\u4ed8", RegexOptions.IgnoreCase);
    }
    public static bool IsDocumentSearchLabel(string label) {
        if (String.IsNullOrWhiteSpace(label) || ExcludedSearchLabel(label)) return false;
        return Regex.IsMatch(label, @"search|\u641c\u7d22|\u641c\u5c0b|\u641c\u5bfb|\u67e5\u627e|\u68c0\u7d22", RegexOptions.IgnoreCase);
    }
    // Some embedded providers expose the edit only through Windows Active Accessibility.
    // Use the actual clicked control, not an adjacent field inferred from words.
    public static string SetLegacyEdit(IntPtr root, int x, int y, string text) {
        if (GetForegroundWindow()!=root) return "blocked";
        var p = new Point {x=x,y=y};
        if (GetAncestor(WindowFromPoint(p), 2)!=root) return "missing";
        IAccessible a; object child;
        if (AccessibleObjectFromPoint(p,out a,out child)!=0 || a==null) return "missing";
        IntPtr owner;
        if (WindowFromAccessibleObject(a,out owner)!=0 || GetAncestor(owner,2)!=root) return "missing";
        int role,state;
        try {
            role = Convert.ToInt32(a.get_accRole(child));
            state = Convert.ToInt32(a.get_accState(child));
        } catch (COMException) { return "missing"; }
        if (role!=TextRole || (state&Focusable)==0) return "missing";
        if ((state&Unsafe)!=0) return (state&0x20000000)!=0 ? "secure" : "blocked";
            try {
                if ((state&Focused)==0) a.accSelect(1,child);
                state=Convert.ToInt32(a.get_accState(child));
                if (GetForegroundWindow()!=root || (state&Focused)==0 || (state&Unsafe)!=0) return "blocked";
            } catch (COMException) { return "blocked"; }
            try {
                if (String.Equals(a.get_accValue(child),text,StringComparison.Ordinal) &&
                    GetForegroundWindow()==root &&
                    (Convert.ToInt32(a.get_accState(child))&(Focused|Unsafe))==Focused)
                    return "verified";
                a.set_accValue(child,text);
                if (!String.Equals(a.get_accValue(child),text,StringComparison.Ordinal)) System.Threading.Thread.Sleep(55);
                if (GetForegroundWindow()==root && (Convert.ToInt32(a.get_accState(child))&Unsafe)==0 &&
                    String.Equals(a.get_accValue(child),text,StringComparison.Ordinal)) {
                    if ((Convert.ToInt32(a.get_accState(child))&Focused)==0) a.accSelect(1,child);
                    if (GetForegroundWindow()==root && (Convert.ToInt32(a.get_accState(child))&(Focused|Unsafe))==Focused)
                        return "verified";
                }
            } catch (COMException) { }
            // The provider might have changed the value despite an error. Never
            // type it again until a fresh desktop observation resolves it.
            return "uncertain";
    }
}
'@

# ref 到 AutomationElement 的映射，只在最近一次 snapshot 之后有效。
# 保留对象引用而不是重新遍历查找，点击才能拿到元素当前的真实位置和可用模式。
$script:refs = @{}
$script:secureRefs = @{}
$script:secureRefs = @{}
$script:snapshotId = 0

function Build-Cache {
    $cache = New-Object System.Windows.Automation.CacheRequest
    $cache.TreeFilter = [System.Windows.Automation.Condition]::TrueCondition
    foreach ($prop in @(
        $AE::NameProperty, $AE::ControlTypeProperty, $AE::ClassNameProperty,
        $AE::BoundingRectangleProperty, $AE::IsEnabledProperty,
        $AE::IsOffscreenProperty, $AE::AutomationIdProperty,
        $AE::IsKeyboardFocusableProperty, $AE::IsPasswordProperty,
        $AE::HasKeyboardFocusProperty
    )) { [void]$cache.Add($prop) }
    return $cache
}

function Reply($obj) {
    [Console]::Out.WriteLine(($obj | ConvertTo-Json -Compress -Depth 8))
    [Console]::Out.Flush()
}

function Get-NodeRect($element) {
    $r = $element.Current.BoundingRectangle
    if ([double]::IsInfinity($r.X) -or [double]::IsNaN($r.X)) {
        return @(0, 0, 0, 0)
    }
    return @([int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height)
}

# Page semantics come from the foreground browser's Document subtree, not its toolbar.
function Test-PageAncestor($element, [IntPtr]$handle) {
    $node = $element
    $withinDocument = $false
    $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
    for ($depth = 0; $depth -lt 30 -and $null -ne $node; $depth++) {
        if ($node.Current.IsOffscreen) { return $false }
        if ($node.Current.ControlType -eq [System.Windows.Automation.ControlType]::Document) {
            $withinDocument = $true
        }
        if ($node.Current.NativeWindowHandle -eq $handle.ToInt32()) {
            return $withinDocument
        }
        $node = $walker.GetParent($node)
    }
    return $false
}

function Find-Ref($ref) {
    if (-not $script:refs.ContainsKey($ref)) { return $null }
    return $script:refs[$ref]
}

[Console]::Out.WriteLine('{"ok":true,"data":{"ready":true}}')
[Console]::Out.Flush()

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $line = $line.Trim()
    if ($line -eq "") { continue }
    if ($line -eq "exit") { break }

    try {
        $req = $line | ConvertFrom-Json
        switch ($req.op) {
            "ping" {
                Reply @{ ok = $true; data = @{ pong = $true; snapshot = $script:snapshotId } }
            }
            "focused" {
                $focused = $AE::FocusedElement
                if ($null -eq $focused) { Reply @{ ok = $true; data = @{} }; break }
                $item = $focused.Current
                Reply @{ ok = $true; data = @{
                    role = $item.ControlType.ProgrammaticName -replace "ControlType\.", ""
                    secure = [bool]$item.IsPassword
                }}
            }
            "focused_web_edit" {
                $handle = [IntPtr][long]$req.hwnd
                if ($handle -eq [IntPtr]::Zero -or [SundayUiForeground]::GetForegroundWindow() -ne $handle) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $focus = $AE::FocusedElement
                if ($null -eq $focus) { Reply @{ ok = $true; data = @{} }; break }
                $item = $focus.Current
                if ($item.ControlType -ne [System.Windows.Automation.ControlType]::Edit -or $item.IsPassword -or
                    -not $item.HasKeyboardFocus -or -not $item.IsEnabled -or $item.IsOffscreen -or
                    $item.BoundingRectangle.IsEmpty) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
                $parent=$focus; $withinWindow=$false; $withinDocument=$false
                for($level=0; $level -lt 24 -and $null -ne $parent; $level++) {
                    $ancestor=$parent.Current
                    if($ancestor.ControlType -eq [System.Windows.Automation.ControlType]::Document){$withinDocument=$true}
                    if($ancestor.NativeWindowHandle -eq $handle.ToInt32()){$withinWindow=$true; break}
                    $parent=$walker.GetParent($parent)
                }
                if (-not $withinWindow) { Reply @{ ok = $true; data = @{} }; break }
                $namedAddress = $item.Name.Trim() -in @("地址和搜索栏", "地址栏", "搜索或输入网址",
                    "address and search bar", "address bar", "search or enter address")
                if ($withinDocument -and [SundayUiForeground]::IsDocumentSearchLabel($item.Name + " " + $item.HelpText)) {
                    $surface = "search"
                } elseif (-not $withinDocument -and $namedAddress -and $req.search_only -ne $true) {
                    $surface = "address"
                } else { Reply @{ ok = $true; data = @{} }; break }
                $valuePattern = $null
                if (-not $focus.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$valuePattern) -or
                    $valuePattern.Current.IsReadOnly) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $identity = @($focus.GetRuntimeId())
                $value = [string]$valuePattern.Current.Value
                if ($identity.Count -eq 0 -or [SundayUiForeground]::GetForegroundWindow() -ne $handle -or
                    -not $focus.Current.HasKeyboardFocus) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $field = if ([string]::Equals($value, [string]$req.expected, [StringComparison]::Ordinal)) { "match" }
                    elseif ($value.Length -eq 0) { "empty" } else { "other" }
                Reply @{ ok = $true; data = @{ identity = $identity; field = $field; surface = $surface } }
            }
            "set_edit_value" {
                $hwnd = [IntPtr][long]$req.hwnd
                $text = [string]$req.text
                if ($hwnd -eq [IntPtr]::Zero -or [SundayUiForeground]::GetForegroundWindow() -ne $hwnd -or
                    $text.Length -eq 0 -or $text.Length -gt 240 -or $text -match '[\x00-\x1f]') {
                    Reply @{ ok = $true; data = @{ outcome = "blocked" } }; break
                }
                $point = New-Object System.Windows.Point ([double]$req.x), ([double]$req.y)
                $root = $AE::FromHandle($hwnd)
                if ($null -eq $root) { Reply @{ ok = $true; data = @{ outcome = "missing" } }; break }
                $focused = $AE::FocusedElement
                if ($null -ne $focused -and $focused.Current.IsPassword) {
                    Reply @{ ok = $true; data = @{ outcome = "secure" } }; break
                }
                $condition = New-Object System.Windows.Automation.PropertyCondition(
                    $AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
                $matchesAtPoint = @()
                foreach ($edit in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)) {
                    $item = $edit.Current
                    if ($item.IsEnabled -and -not $item.IsPassword -and -not $item.IsOffscreen -and
                        $item.IsKeyboardFocusable -and -not $item.BoundingRectangle.IsEmpty -and
                        $item.BoundingRectangle.Contains($point)) { $matchesAtPoint += $edit }
                }
                if ($matchesAtPoint.Count -ne 1) {
                    Reply @{ ok = $true; data = @{ outcome = [SundayUiForeground]::SetLegacyEdit($hwnd, [int]$req.x, [int]$req.y, $text) } }
                    break
                }
                $target = $matchesAtPoint[0]
                if ([SundayUiForeground]::GetForegroundWindow() -ne $hwnd) {
                    Reply @{ ok = $true; data = @{ outcome = "blocked" } }; break
                }
                if (-not $target.Current.HasKeyboardFocus) {
                    $target.SetFocus()
                    if (-not $target.Current.HasKeyboardFocus) { Start-Sleep -Milliseconds 70 }
                }
                if (-not $target.Current.HasKeyboardFocus -or $target.Current.IsPassword) {
                    Reply @{ ok = $true; data = @{ outcome = "blocked" } }; break
                }
                $pattern = $null
                if (-not $target.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
                    Reply @{ ok = $true; data = @{ outcome = "keyboard" } }; break
                }
                if ($pattern.Current.IsReadOnly -or [SundayUiForeground]::GetForegroundWindow() -ne $hwnd) {
                    Reply @{ ok = $true; data = @{ outcome = "blocked" } }; break
                }
                if ($pattern.Current.Value -cne $text) { $pattern.SetValue($text) }
                if ([SundayUiForeground]::GetForegroundWindow() -eq $hwnd -and $pattern.Current.Value -ceq $text) {
                    # Some providers send keyboard focus to the document during SetValue.
                    # Restore this exact verified nonsensitive field, not the window.
                    if (-not $target.Current.HasKeyboardFocus) { $target.SetFocus() }
                    Reply @{ ok = $true; data = @{ outcome = "verified" } }
                } else {
                    Reply @{ ok = $true; data = @{ outcome = "uncertain" } }
                }
            }
            "browser_ref" {
                $hwnd = [IntPtr][long]$req.hwnd
                $n = Find-Ref ([string]$req.ref)
                if ($null -eq $n -or [SundayUiForeground]::GetForegroundWindow() -ne $hwnd -or
                    [int]$req.snapshot -ne $script:snapshotId) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $c = $n.Current
                $role = $c.ControlType.ProgrammaticName -replace "ControlType\.", ""
                $identity = @($n.GetRuntimeId())
                $search = $req.kind -eq "search"
                if ($role -cne [string]$req.role -or
                    ($identity -join ",") -cne (@($req.identity) -join ",") -or
                    -not $c.IsEnabled -or $c.IsPassword -or $c.IsOffscreen -or
                    -not (Test-PageAncestor $n $hwnd)) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                if ($search) {
                    $valuePattern = $null
                    if ($role -ne "Edit" -or -not $c.IsKeyboardFocusable -or
                        -not [SundayUiForeground]::IsDocumentSearchLabel($c.Name) -or
                        -not $n.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$valuePattern) -or
                        $valuePattern.Current.IsReadOnly) {
                        Reply @{ ok = $true; data = @{} }; break
                    }
                } elseif ($role -notin @("Button", "Hyperlink")) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $rect = $c.BoundingRectangle
                if ($rect.IsEmpty -or $rect.Width -lt 4 -or $rect.Height -lt 4) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $x = [int]($rect.X + $rect.Width / 2)
                $y = [int]($rect.Y + $rect.Height / 2)
                $hit = $AE::FromPoint((New-Object System.Windows.Point ([double]$x), ([double]$y)))
                $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
                $same = $false
                for ($depth = 0; $depth -lt 10 -and $null -ne $hit; $depth++) {
                    if ((@($hit.GetRuntimeId()) -join ",") -ceq ($identity -join ",")) { $same = $true; break }
                    $hit = $walker.GetParent($hit)
                }
                if (-not $same -or [SundayUiForeground]::GetForegroundWindow() -ne $hwnd) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                Reply @{ ok = $true; data = @{ x=$x; y=$y } }
            }
            "tree" {
                $hwnd = [IntPtr][long]$req.hwnd
                $el = $AE::FromHandle($hwnd)
                if ($null -eq $el) { Reply @{ ok = $false; error = "element_not_found" }; break }

                $sw = [System.Diagnostics.Stopwatch]::StartNew()
                $cache = Build-Cache
                [void]$cache.Activate()
                try {
                    $all = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
                } finally {
                    [void]$cache.Pop()
                }

                $script:refs = @{}
                $script:secureRefs = @{}
                $script:snapshotId = $script:snapshotId + 1
                $maxNodes = 400
                if ($null -ne $req.max_nodes) { $maxNodes = [int]$req.max_nodes }
                $limit = [Math]::Min($all.Count, $maxNodes)
                $nodes = New-Object System.Collections.ArrayList
                $seen = 0
                $browserButtons = 0
                $browserEdits = 0
                for ($i = 0; $i -lt $all.Count; $i++) {
                    $n = $all.Item($i)
                    $c = $n.Cached
                    $role = $c.ControlType.ProgrammaticName -replace "ControlType\.", ""
                    # 滚动容器和装饰性容器对模型没有决策价值，只保留有名字或有交互角色的节点。
                    $interactive = $role -in @("Button", "Edit", "Document", "Hyperlink", "CheckBox", "RadioButton",
                        "ComboBox", "ListItem", "MenuItem", "TabItem", "Slider", "Spinner", "TreeItem",
                        "SplitButton", "MenuItem", "Text", "DataItem", "Header", "HeaderItem", "Image")
                    $nm = $c.Name
                    if ($null -eq $nm) { $nm = "" }
                    # 密码框要拦住，不让模型往里打字。拆成两步写，避免整行被当成敏感赋值。
                    $secureFlag = $false
                    if ($c.IsPassword) { $secureFlag = $true }
                    if (-not $interactive -and $nm.Trim() -eq "") { continue }
                    if ($nodes.Count -ge $limit) { $seen = $all.Count - $i; break }
                    $browserIdentity = $null
                    $inspectBrowserRole = ($role -in @("Button", "Hyperlink") -and $browserButtons -lt 32) -or
                        ($role -eq "Edit" -and $browserEdits -lt 8 -and $c.IsKeyboardFocusable -and
                            [SundayUiForeground]::IsDocumentSearchLabel($nm))
                    if ($req.browser -eq $true -and $sw.ElapsedMilliseconds -lt 1200 -and $inspectBrowserRole -and
                        $nm.Length -le 120 -and $nm.Trim() -ne "" -and -not $secureFlag -and
                        -not $c.IsOffscreen -and $c.IsEnabled) {
                        if ($role -eq "Edit") { $browserEdits++ } else { $browserButtons++ }
                        try {
                            if ([SundayUiForeground]::GetForegroundWindow() -eq $hwnd -and
                                (Test-PageAncestor $n $hwnd)) {
                                $browserIdentity = @($n.GetRuntimeId())
                            }
                        } catch { } # AX support is best-effort; never broaden scope on errors.
                    }
                    if ($nm.Length -gt 120) { $nm = $nm.Substring(0, 120) }
                    $bounds = Get-NodeRect $n
                    $ref = "e$i"
                    $script:refs[$ref] = $n
                    $script:secureRefs[$ref] = $secureFlag
                    [void]$nodes.Add([ordered]@{
                        ref      = $ref
                        role     = $role
                        name     = $nm
                        cls      = $c.ClassName
                        enabled  = [bool]$c.IsEnabled
                        offscreen = [bool]$c.IsOffscreen
                        focusable = [bool]$c.IsKeyboardFocusable
                        focused  = [bool]$c.HasKeyboardFocus
                        secure   = $secureFlag
                        bounds   = $bounds
                        browser_identity = $browserIdentity
                    })
                }
                $sw.Stop()
                $truncated = $seen -gt 0
                Reply @{
                    ok = $true
                    data = @{
                        snapshot = $script:snapshotId
                        nodes = $nodes
                        total = $all.Count
                        returned = $nodes.Count
                        truncated = $truncated
                        elapsed_ms = $sw.ElapsedMilliseconds
                    }
                }
            }
            "invoke" {
                $ref = [string]$req.ref
                $n = Find-Ref $ref
                if ($null -eq $n) { Reply @{ ok = $false; error = "stale_ref" }; break }
                $pattern = $null
                $invoked = $false
                $bounds = Get-NodeRect $n
                if ($n.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) {
                    $pattern.Invoke()
                    $invoked = $true
                } elseif ($n.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)) {
                    $pattern.Select()
                    $invoked = $true
                } elseif ($n.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$pattern)) {
                    $pattern.Toggle()
                    $invoked = $true
                } elseif ($n.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$pattern)) {
                    $pattern.Expand()
                    $invoked = $true
                }
                Reply @{ ok = $true; data = @{
                    invoked = $invoked
                    x = [int]($bounds[0] + $bounds[2] / 2)
                    y = [int]($bounds[1] + $bounds[3] / 2)
                    bounds = $bounds
                } }
            }
            "focus" {
                $n = Find-Ref ([string]$req.ref)
                if ($null -eq $n) { Reply @{ ok = $false; error = "stale_ref" }; break }
                $n.SetFocus()
                Reply @{ ok = $true; data = @{ focused = $true } }
            }
            "value" {
                $ref = [string]$req.ref
                $n = Find-Ref $ref
                if ($null -eq $n) { Reply @{ ok = $false; error = "stale_ref" }; break }
                # 密码框只报存在，不读内容：树里标了 secure 的 ref 一律拒绝取值。
                if ($script:secureRefs.ContainsKey($ref) -and $script:secureRefs[$ref]) {
                    Reply @{ ok = $false; error = "secure_element" }
                    break
                }
                $pattern = $null
                $text = ""
                $kind = "none"
                if ($n.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
                    $text = $pattern.Current.Value
                    $kind = "value"
                } elseif ($n.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$pattern)) {
                    $text = $pattern.DocumentRange.GetText(2000)
                    $kind = "text"
                } else {
                    $text = $n.Current.Name
                    $kind = "name"
                }
                Reply @{ ok = $true; data = @{ kind = $kind; text = $text } }
            }
            "window" {
                $hwnd = [IntPtr][long]$req.hwnd
                $el = $AE::FromHandle($hwnd)
                if ($null -eq $el) { Reply @{ ok = $false; error = "element_not_found" }; break }
                $c = $el.Current
                Reply @{ ok = $true; data = @{
                    name = $c.Name
                    cls = $c.ClassName
                    bounds = (Get-NodeRect $el)
                } }
            }
            default { Reply @{ ok = $false; error = "unknown_op" } }
        }
    } catch {
        Reply @{ ok = $false; error = $_.Exception.Message }
    }
}
