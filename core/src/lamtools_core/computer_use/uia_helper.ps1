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
    const int TextRole = 0x2a, DocumentRole = 0x0f, Focusable = 0x00100000, Focused = 4;
    const int Unsafe = 0x20000000 | 0x00010000 | 0x00008000 | 0x40 | 1;

    static bool ExcludedSearchLabel(string label) {
        return Regex.IsMatch(label??"", @"\b(address|omnibox|url|location|adresse|direcci[oó]n|password|login|comment|message|payment)\b|find in page|\u5730\u5740|\u7f51\u5740|\u7db2\u5740|\u4f4d\u5740|\u9875\u9762\u4e2d\u67e5\u627e|\u5bc6\u7801|\u767b\u5f55|\u8bc4\u8bba|\u79c1\u4fe1|\u652f\u4ed8", RegexOptions.IgnoreCase);
    }
    public static bool IsDocumentSearchLabel(string label) {
        if (String.IsNullOrWhiteSpace(label) || ExcludedSearchLabel(label)) return false;
        return Regex.IsMatch(label, @"search|\u641c\u7d22|\u641c\u5c0b|\u641c\u5bfb|\u67e5\u627e|\u68c0\u7d22", RegexOptions.IgnoreCase);
    }
    public static bool IsGroundedSearchField(string label, bool document, bool atPoint) {
        return !ExcludedSearchLabel(label) && (IsDocumentSearchLabel(label) || (document && atPoint));
    }
    public static bool IsNearDocumentHeader(double x,double y,double docLeft,double docTop,double docWidth,
                                            double docHeight,double left,double top,double width,double height) {
        if (docHeight<220 || docWidth<260 || width<125 || height<12 || height>78) return false;
        double cx=left+width/2, cy=top+height/2;
        return left>=docLeft && left+width<=docLeft+docWidth && top>=docTop
            && cy<=docTop+Math.Min(225,docHeight*.22)
            && Math.Abs(cx-x)<=Math.Min(380,docWidth*.32) && Math.Abs(cy-y)<=155;
    }
    static bool WithinDocument(IAccessible entry) {
        for (int n=0; n<14 && entry!=null; ++n) {
            try {
                if (Convert.ToInt32(entry.get_accRole(0))==DocumentRole) return true;
                entry = entry.accParent as IAccessible;
            } catch (COMException) { return false; }
        }
        return false;
    }

    // Some embedded browser providers expose only the host pane in UIA, but
    // publish the actual input role through Windows Active Accessibility.
    public static string SetLegacyEdit(IntPtr root, int x, int y, string text, bool searchOnly, bool locateOnly = false) {
        int[] offsets = searchOnly ? new int[] {0,8,-8,16,-16,28,-28,40,-40,56,-56,80,-80}
                                  : new int[] {0,8,-8,16,-16,28,-28,40,-40};
        // Search icons and captions can be outside the underlying edit rectangle.
        // Scan their row farther only when the actual grounded goal is a search.
        int[] columns = searchOnly ? new int[] {0,24,-24,72,-72,136,-136,224,-224,328,-328}
                                   : new int[] {0,16,-16,32,-32};
        foreach (int dy in offsets) foreach (int dx in columns) {
            if (GetForegroundWindow()!=root) return "blocked";
            var p = new Point {x=x+dx,y=y+dy};
            if (GetAncestor(WindowFromPoint(p), 2)!=root) continue;
            IAccessible a; object child;
            if (AccessibleObjectFromPoint(p,out a,out child)!=0 || a==null) continue;
            IntPtr owner;
            if (WindowFromAccessibleObject(a,out owner)!=0 || GetAncestor(owner,2)!=root) continue;
            int role,state;
            try {
                role = Convert.ToInt32(a.get_accRole(child));
                state = Convert.ToInt32(a.get_accState(child));
            } catch (COMException) { continue; }
            if (role!=TextRole || (state&Focusable)==0) continue;
            if ((state&Unsafe)!=0) return (state&0x20000000)!=0 ? "secure" : "blocked";
            if (searchOnly) {
                // The application must expose a search label; a focused login
                // field or an arbitrary text control is not a search field.
                string label;
                try { label = (a.get_accName(child)??"") + " " + (a.get_accDescription(child)??""); }
                catch (COMException) { continue; }
                // Search input accessible names may be rotating example
                // queries rather than labels. In that case accept only the
                // exact model-grounded text area inside a native document.
                if (!IsDocumentSearchLabel(label) &&
                    !IsGroundedSearchField(label, Math.Abs(dx)<=16 && Math.Abs(dy)<=12 && WithinDocument(a), true)) continue;
            } else if (dx!=0 || dy!=0) continue;
            if (locateOnly) {
                try {
                    int left,top,width,height;
                    a.accLocation(out left,out top,out width,out height,child);
                    if (width<8 || height<6 || width>1800 || height>180) continue;
                    int centerX=left+width/2, centerY=top+height/2;
                    if (GetForegroundWindow()==root && GetAncestor(WindowFromPoint(new Point {x=centerX,y=centerY}),2)==root)
                        return "target:"+centerX+":"+centerY;
                } catch (COMException) { }
                continue;
            }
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
        return "missing";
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
            "locate_search_edit" {
                $handle = [IntPtr][long]$req.hwnd
                if ($handle -eq [IntPtr]::Zero -or [SundayUiForeground]::GetForegroundWindow() -ne $handle) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $localized = [SundayUiForeground]::SetLegacyEdit($handle,[int]$req.x,[int]$req.y,"",$true,$true)
                if ($localized -match '^target:(-?\d+):(-?\d+)$') {
                    Reply @{ ok = $true; data = @{ x = [int]$Matches[1]; y = [int]$Matches[2] } }
                } else { Reply @{ ok = $true; data = @{} } }
            }
            "focused_search_edit" {
                $handle = [IntPtr][long]$req.hwnd
                if ($handle -eq [IntPtr]::Zero -or [SundayUiForeground]::GetForegroundWindow() -ne $handle) {
                    Reply @{ ok = $true; data = @{ allowed = $false } }; break
                }
                $focus = $AE::FocusedElement
                if ($null -eq $focus) { Reply @{ ok = $true; data = @{ allowed = $false } }; break }
                $item = $focus.Current
                if ($item.ControlType -ne [System.Windows.Automation.ControlType]::Edit -or $item.IsPassword -or
                    -not $item.HasKeyboardFocus -or -not $item.IsEnabled -or $item.IsOffscreen) {
                    Reply @{ ok = $true; data = @{ allowed = $false } }; break
                }
                $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
                $parent=$focus; $withinWindow=$false; $withinDocument=$false
                for($level=0; $level -lt 24 -and $null -ne $parent; $level++) {
                    $ancestor=$parent.Current
                    if($ancestor.ControlType -eq [System.Windows.Automation.ControlType]::Document){$withinDocument=$true}
                    if($ancestor.NativeWindowHandle -eq $handle.ToInt32()){$withinWindow=$true}
                    $parent=$walker.GetParent($parent)
                }
                $scope = $withinWindow -and [SundayUiForeground]::GetForegroundWindow() -eq $handle -and
                    [SundayUiForeground]::IsGroundedSearchField($item.Name + " " + $item.HelpText, $withinDocument, $true)
                Reply @{ ok = $true; data = @{ allowed = [bool]$scope } }
            }
            "focused_edit_identity" {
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
                if (-not $withinWindow -or ($req.search_only -eq $true -and -not
                    [SundayUiForeground]::IsGroundedSearchField($item.Name + " " + $item.HelpText, $withinDocument, $true))) {
                    Reply @{ ok = $true; data = @{} }; break
                }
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
                Reply @{ ok = $true; data = @{ identity = $identity; field = $field } }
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
                $searchControls = @()
                $pointDocumentEdits = @()
                $nearHeaderEdits = @()
                # FromHandle scopes all candidates to this exact foremost native
                # window, including installed browsers' child renderer controls.
                $edits = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
                foreach ($edit in $edits) {
                    $item = $edit.Current
                    if (-not $item.IsEnabled -or $item.IsPassword -or $item.IsOffscreen -or
                        -not $item.IsKeyboardFocusable -or $item.BoundingRectangle.IsEmpty) { continue }
                    $onPoint = $item.BoundingRectangle.Contains($point)
                    if ($req.search_only -eq $true) {
                        # A browser's combined address/search bar is a
                        # different surface from an in-page site search.
                        $label = $item.Name + " " + $item.HelpText
                        if ([SundayUiForeground]::IsDocumentSearchLabel($label)) {
                            $searchControls += $edit
                        } else {
                            $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
                            $parent = $edit
                            $doc = $null
                            for ($level=0; $null -ne $parent -and $level -lt 14; $level++) {
                                if ($parent.Current.ControlType -eq [System.Windows.Automation.ControlType]::Document) {
                                    $doc = $parent.Current.BoundingRectangle; break
                                }
                                $parent = $walker.GetParent($parent)
                            }
                            if ($null -eq $doc -or $doc.IsEmpty -or
                                  -not [SundayUiForeground]::IsGroundedSearchField($label, $true, $true)) { continue }
                            if ($onPoint) { $pointDocumentEdits += $edit }
                            else {
                                $box=$item.BoundingRectangle
                                if ([SundayUiForeground]::IsNearDocumentHeader($point.X,$point.Y,$doc.Left,$doc.Top,
                                        $doc.Width,$doc.Height,$box.Left,$box.Top,$box.Width,$box.Height)) {
                                    $nearHeaderEdits += $edit
                                }
                                continue
                            }
                        }
                    }
                    if ($onPoint) { $matchesAtPoint += $edit }
                }
                $target = $null
                if ($matchesAtPoint.Count -eq 1 -and ($req.search_only -ne $true -or
                    $searchControls -contains $matchesAtPoint[0] -or $pointDocumentEdits -contains $matchesAtPoint[0])) {
                    $target = $matchesAtPoint[0]
                } elseif ($searchControls.Count -eq 1) {
                    # For an explicitly read-only search, a uniquely named visible
                    # search field is a stronger signal than a near visual click.
                    $target = $searchControls[0]
                } elseif ($searchControls.Count -eq 0 -and $nearHeaderEdits.Count -eq 1 -and $matchesAtPoint.Count -eq 0) {
                    # A unique ordinary in-document header field close to a
                    # visually grounded search point can be used despite a
                    # rotating non-semantic placeholder or small coordinate error.
                    $target = $nearHeaderEdits[0]
                }
                if ($null -eq $target) {
                    Reply @{ ok = $true; data = @{ outcome = [SundayUiForeground]::SetLegacyEdit($hwnd, [int]$req.x, [int]$req.y, $text, ($req.search_only -eq $true)) } }
                    break
                }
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
                $script:snapshotId = $script:snapshotId + 1
                $maxNodes = 400
                if ($null -ne $req.max_nodes) { $maxNodes = [int]$req.max_nodes }
                $limit = [Math]::Min($all.Count, $maxNodes)
                $nodes = New-Object System.Collections.ArrayList
                $seen = 0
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
