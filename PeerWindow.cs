using System;
using System.IO;
using System.Diagnostics;
using System.Drawing;
using System.Text;
using System.Windows.Forms;
using System.Threading;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class PeerWindow : Form {
    string dir = AppDomain.CurrentDomain.BaseDirectory;
    WebView2 view = new WebView2();
    Process bridge;
    bool test, closing, busy;
    static Mutex singleton;
    const string Title = "PeerLink   ·   三人群聊";
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr FindWindow(string c,string t);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr p);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr p,int n);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr p);

    [STAThread] public static void Main(string[] args) {
        bool preview = args.Length == 1 && args[0]=="--preview";
        if (!preview) {
            bool first;
            singleton=new Mutex(true,@"Local\PeerLink_Window_1_7",out first);
            if(!first) {
                var other=FindWindow(null,Title);
                if(other!=IntPtr.Zero){if(IsIconic(other))ShowWindow(other,9);SetForegroundWindow(other);}
                return;
            }
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new PeerWindow(preview));
        GC.KeepAlive(singleton);
    }

    public PeerWindow(bool preview) {
        test=preview;
        Text=Title;
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition=FormStartPosition.CenterScreen;
        BackColor=Color.White;
        var screen=Screen.PrimaryScreen.WorkingArea;
        double scale;
        using(Graphics z=Graphics.FromHwnd(IntPtr.Zero)) scale=z.DpiX/96.0;
        Size=new Size(Math.Min((int)(1180*scale),screen.Width-24),Math.Min((int)(836*scale),screen.Height-24));
        MinimumSize=new Size(750,540);
        view.Dock=DockStyle.Fill;
        Controls.Add(view);
        Shown+=Boot;
        FormClosing+=OnClose;
    }
    void OnClose(object sender,FormClosingEventArgs e) {
        if (!test && busy && e.CloseReason==CloseReason.UserClosing &&
            MessageBox.Show("关闭后将停止后续发言，已发出的请求仍会在后台完成。要关闭吗？","PeerLink",
                MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes) {e.Cancel=true;return;}
        closing=true;
        try {if(bridge!=null)bridge.StandardInput.Close();}catch{}
    }
    void Fail(string reason) {
        if(closing)return;
        if(test) File.WriteAllText(Path.Combine(dir,"preview-error.txt"),reason);
        else MessageBox.Show(reason,"PeerLink",MessageBoxButtons.OK,MessageBoxIcon.Warning);
        busy=false;
        Close();
    }
    string FindPython() {
        var configured=Environment.GetEnvironmentVariable("PEERLINK_PYTHON");
        if(!String.IsNullOrWhiteSpace(configured)) {
            if(Path.IsPathRooted(configured) && File.Exists(configured))return configured;
            throw new FileNotFoundException("请将 PEERLINK_PYTHON 设为 Python 可执行文件的完整路径。");
        }
        string local=Path.Combine(dir,".venv","Scripts","python.exe");
        if(File.Exists(local))return local;
        foreach(string folder in (Environment.GetEnvironmentVariable("PATH")??"").Split(';')) {
            var candidate=folder.Trim().Trim('"');
            if(!Path.IsPathRooted(candidate) || candidate.IndexOf("WindowsApps",StringComparison.OrdinalIgnoreCase)>=0)continue;
            string p=Path.Combine(candidate,"python.exe");
            if(File.Exists(p))return p;
        }
        throw new FileNotFoundException("请安装 Python 3.11+，或按 README 创建 .venv。");
    }
    async void Boot(object sender,EventArgs args) {
        try {
            var appDir=new DirectoryInfo(dir);
            var folder=Path.Combine(appDir.FullName,test?"PreviewView":"View");
            var opts=new CoreWebView2EnvironmentOptions("--disable-features=msEdgeSidebarV2 --disable-background-networking");
            var env=await CoreWebView2Environment.CreateAsync(null,folder,opts);
            await view.EnsureCoreWebView2Async(env);
            var core=view.CoreWebView2;
            view.AllowExternalDrop=true;
            core.Settings.AreDevToolsEnabled=false;
            core.Settings.AreHostObjectsAllowed=false;
            core.Settings.AreDefaultContextMenusEnabled=false;
            core.Settings.IsStatusBarEnabled=false;
            core.Settings.IsPasswordAutosaveEnabled=false;
            core.Settings.IsGeneralAutofillEnabled=false;
            core.NewWindowRequested+=(a,b)=>{b.Handled=true;};
            core.PermissionRequested+=(a,b)=>{b.State=CoreWebView2PermissionState.Deny;};
            core.NavigationStarting+=(a,b)=>{if (b.Uri!="about:blank" && !b.Uri.StartsWith("data:text/html"))b.Cancel=true;};
            core.DownloadStarting+=(a,b)=>{b.Cancel=true;};
            core.WebMessageReceived+=Incoming;
            string python=FindPython();
            var s=new ProcessStartInfo(python,"-I -B \""+Path.Combine(dir,"peerlink_ui.py")+"\"") {
                UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=dir,
                RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
                StandardOutputEncoding=new UTF8Encoding(false),StandardErrorEncoding=new UTF8Encoding(false)
            };
            s.EnvironmentVariables.Remove("PEERLINK_PREVIEW");
            if(test){
                s.EnvironmentVariables["LOCALAPPDATA"]=Path.Combine(dir,"fixture");
                s.EnvironmentVariables["PEERLINK_PREVIEW"]="1";
            }
            s.EnvironmentVariables.Remove("OPENAI_API_KEY");s.EnvironmentVariables.Remove("GEMINI_API_KEY");
            s.EnvironmentVariables.Remove("CODEX_API_KEY");s.EnvironmentVariables.Remove("PEERLINK_CHILD");
            bridge=new Process(){StartInfo=s,EnableRaisingEvents=true};
            bridge.OutputDataReceived+=(o,v)=>{
                if(v.Data!=null && !closing && IsHandleCreated) {
                    BeginInvoke((Action)(()=>{if(!closing)core.PostWebMessageAsJson(v.Data);}));
                }
            };
            bridge.ErrorDataReceived+=(o,v)=>{};
            bridge.Exited+=(o,v)=>{if(!closing && IsHandleCreated) BeginInvoke((Action)(()=>Fail("本地通信进程意外退出。请检查程序文件后重新打开。")));};
            bridge.Start();
            bridge.BeginOutputReadLine();
            bridge.BeginErrorReadLine();
            core.NavigateToString(File.ReadAllText(Path.Combine(dir,"view.html"),Encoding.UTF8));
            if(test) {
                for(int i=0;i<45;i++){
                    await System.Threading.Tasks.Task.Delay(220);
                    if(await core.ExecuteScriptAsync("document.body.dataset.ready==='yes'")=="true")break;
                }
                await System.Threading.Tasks.Task.Delay(550);
                using(var output=File.Create(Path.Combine(dir,"preview.png")))
                    await core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,output);
                string verify=await core.ExecuteScriptAsync("window.smokeTest ? window.smokeTest() : 'failed'");
                File.WriteAllText(Path.Combine(dir,"preview-results.txt"),verify);
                await System.Threading.Tasks.Task.Delay(250);
                using(var output=File.Create(Path.Combine(dir,"compose.png")))
                    await core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,output);
                Close();
            }
        }catch(Exception ex){Fail(ex.Message);}
    }
    void Transmit(string line) {
        byte[] bytes=Encoding.UTF8.GetBytes(line+"\n");
        bridge.StandardInput.BaseStream.Write(bytes,0,bytes.Length);
        bridge.StandardInput.BaseStream.Flush();
    }
    // A proposed path from the composer is inert until the person at the keyboard
    // confirms it. Browser JSON and assistant output cannot call the scanner.
    void ReadPath(string scope,string suggestions) {
        if(closing || test)return;
        try {
            string proposed=Encoding.UTF8.GetString(Convert.FromBase64String(suggestions));
            if(proposed.Length>12000 || proposed.IndexOf('\0')>=0)return;
            using(var f=new Form()){
                f.Text="PeerLink  ·  只读查看本机文件";
                f.StartPosition=FormStartPosition.CenterParent;
                f.FormBorderStyle=FormBorderStyle.FixedDialog;
                f.MaximizeBox=f.MinimizeBox=f.ShowInTaskbar=false;
                f.AutoScaleDimensions=new SizeF(96,96);
                f.AutoScaleMode=AutoScaleMode.Dpi;
                f.BackColor=Color.White;
                f.Font=new Font("Microsoft YaHei UI",10F);
                f.ClientSize=new Size(620,304);
                var head=new Label{Text="确认要读取的文件或文件夹",Left=22,Top=20,Width=570,Height=29,Font=new Font(f.Font,FontStyle.Bold)};
                var tip=new Label{Text="每行一条本地完整路径。只在本机预览，确认引用并发送后才会分享。",Left=22,Top=52,Width=580,Height=28};
                var input=new TextBox{Left=23,Top=85,Width=572,Height=103,Multiline=true,ScrollBars=ScrollBars.Both,WordWrap=false,MaxLength=12000,AcceptsReturn=true};
                input.Text=proposed.Replace("\r","").Replace("\n","\r\n");
                var warn=new Label{Left=22,Top=198,Width=580,Height=40,ForeColor=Color.DimGray,Text="将替换当前待选资料。文件夹会包含子目录，自动过滤部分敏感文件。"};
                var read=new Button{Text="只读预览",Left=480,Top=248,Width=115,Height=36,BackColor=Color.FromArgb(91,77,201),ForeColor=Color.White,FlatStyle=FlatStyle.Flat};
                var cancel=new Button{Text="取消",Left=380,Top=248,Width=90,Height=36,DialogResult=DialogResult.Cancel};
                var plain=new Button{Text="仅作为文字",Visible=proposed.Length>0,Left=22,Top=248,Width=120,Height=36,DialogResult=DialogResult.Ignore};
                f.Controls.AddRange(new Control[]{head,tip,input,warn,plain,cancel,read});
                f.CancelButton=cancel;f.AcceptButton=read;
                string[] approved=null;
                read.Click+=(sender,args)=>{
                    var paths=new System.Collections.Generic.List<string>();
                    foreach(string line in input.Lines){
                        string path=line.Trim().Trim('"','\'','“','”').Trim();
                        if(path.Length==0)continue;
                        if(!System.Text.RegularExpressions.Regex.IsMatch(path,@"\A[A-Za-z]:[\\/][^:*?<>|\x00-\x1f""]+\z") ||
                           System.Text.RegularExpressions.Regex.IsMatch(path,@"[\\/]\.\.([\\/]|$)") || paths.Count==80) {
                            warn.Text="请使用完整的本机路径，例如 D:\\资料\\样例。最多 80 条，不支持网络位置或通配符。";
                            warn.ForeColor=Color.Firebrick;return;
                        }
                        paths.Add(path);
                    }
                    if(paths.Count==0){input.Focus();return;}
                    approved=Array.ConvertAll(paths.ToArray(),x=>Convert.ToBase64String(Encoding.UTF8.GetBytes(x)));
                    f.DialogResult=DialogResult.OK;
                };
                var result=f.ShowDialog(this);
                if(result==DialogResult.OK && approved!=null)Transmit("!read|"+scope+"|"+String.Join(",",approved));
                else if(result==DialogResult.Ignore)Transmit("!plain|"+scope+"|");
            }
        }catch{if(!closing)MessageBox.Show(this,"无法处理这条路径。请用添加文件或项目文件夹。","PeerLink");}
    }

    void Pick(string type,string scope) {
        if(closing || test)return;
        try {
            string[] paths;
            if(type=="files"){
                using(var f=new OpenFileDialog()){
                    f.Title="选择共享资料（支持多选）";
                    f.Filter="文档、表格和演示文稿|*.pdf;*.docx;*.xlsx;*.pptx;*.ppt;*.txt;*.csv;*.tsv;*.md;*.tex|所有文件（包括代码、图片和视频）|*.*|图片和视频|*.jpg;*.jpeg;*.png;*.bmp;*.webp;*.tif;*.tiff;*.mp4;*.m4v;*.mov;*.avi;*.mkv;*.webm";
                    f.FilterIndex=2; f.Multiselect=true; f.CheckFileExists=true;
                    f.RestoreDirectory=true; f.DereferenceLinks=false;
                    if(f.ShowDialog(this)!=DialogResult.OK)return;
                    paths=f.FileNames;
                }
            }else{
                using(var f=new FolderBrowserDialog()){
                    f.Description="选择项目文件夹，稍后可预览将分享的文字、幻灯片、图片与视频抽帧";
                    f.ShowNewFolderButton=false;
                    if(f.ShowDialog(this)!=DialogResult.OK)return;
                    paths=new string[]{f.SelectedPath};
                }
            }
            if(paths.Length>80){MessageBox.Show(this,"一次最多选择 80 个文件，也可以选择文件夹。","PeerLink");return;}
            AddFiles(scope,paths);
        }catch{if(!closing)MessageBox.Show(this,"未能读取所选路径。","PeerLink");}
    }
    void AddFiles(string scope,string[] paths) {
        string[] encoded=Array.ConvertAll(paths,p=>Convert.ToBase64String(Encoding.UTF8.GetBytes(p)));
        Transmit("!pick|"+scope+"|"+String.Join(",",encoded));
    }
    void Dropped(string scope,CoreWebView2WebMessageReceivedEventArgs e) {
        // Only WebView2's native handles carry authority, never a JS path or URL.
        if(!System.Text.RegularExpressions.Regex.IsMatch(scope,@"\A[a-f0-9]{24}\z"))return;
        try {
            var objects=e.AdditionalObjects;
            if(objects==null || objects.Count==0 || objects.Count>80)throw new InvalidDataException();
            var paths=new string[objects.Count];
            for(int i=0;i<objects.Count;i++) {
                var file=objects[i] as CoreWebView2File;
                if(file==null || String.IsNullOrEmpty(file.Path) ||
                   !System.Text.RegularExpressions.Regex.IsMatch(file.Path,@"\A[A-Za-z]:[\\/][^:*?<>|\x00-\x1f""]+\z"))
                    throw new InvalidDataException();
                paths[i]=file.Path;
            }
            AddFiles(scope,paths);
        }catch {
            view.CoreWebView2.PostWebMessageAsJson("{\"type\":\"material_error\",\"scope\":\""+scope+
                "\",\"message\":\"无法获取本机文件。请从资源管理器拖入，或点击添加文件。\"}");
        }
    }
    void Incoming(object sender,CoreWebView2WebMessageReceivedEventArgs e) {
        if(closing || e.Source!="about:blank")return;
        try {
            string text=e.TryGetWebMessageAsString();
            if(text.StartsWith("!"))return; // Reserved for native picker input only.
            if(text.StartsWith("drop|")){Dropped(text.Substring(5),e);return;}
            if(text.StartsWith("paths|")){
                var arr=text.Split('|');
                if(arr.Length==3 && arr[2].Length<=70000 &&
                   System.Text.RegularExpressions.Regex.IsMatch(arr[1],@"\A[a-f0-9]{24}\z"))
                    BeginInvoke((Action)(()=>ReadPath(arr[1],arr[2])));
                return;
            }
            if(text.StartsWith("pick|")){
                var args=text.Split('|');
                if(args.Length==3 && (args[1]=="files" || args[1]=="folder") &&
                    System.Text.RegularExpressions.Regex.IsMatch(args[2],@"\A[a-f0-9]{24}\z")){
                    BeginInvoke((Action)(()=>Pick(args[1],args[2])));
                }
                return;
            }
            if(text.StartsWith("copy:")){Clipboard.SetText(text.Substring(5));return;}
            if(text=="busy" || text=="idle"){busy=text=="busy";return;}
            if(text.Length>130000 || text.IndexOfAny(new char[]{'\r','\n'})>=0)return;
            Transmit(text);
        } catch(Exception ex){if(!closing)MessageBox.Show(ex.Message,"PeerLink");}
    }
}
