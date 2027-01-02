Function CleanPcbField(S : String) : String;
Begin
    Result := StringReplace(S, '|', '/', rfReplaceAll);
    Result := StringReplace(Result, #13, ' ', rfReplaceAll);
    Result := StringReplace(Result, #10, ' ', rfReplaceAll);
End;

Function FmtNum(V : Double) : String;
Begin
    Result := StringReplace(FloatToStr(V), ',', '.', rfReplaceAll);
End;

Procedure ExportPcb;
Var
    ServerDoc : IServerDocument;
    Board : IPCB_Board;
    Iter : IPCB_BoardIterator;
    Comp : IPCB_Component;
    Track : IPCB_Track;
    Via : IPCB_Via;
    Viol : IPCB_Violation;
    Stack : IPCB_LayerStack_V7;
    LayerObj : IPCB_LayerObject_V7;
    OutLines, Inputs : TStringList;
    PcbPath, NetName, LayerName : String;
    Mm, ThickMils : Double;
    LayerCount, CopperUm, InnerCopperUm, OriginXUm, OriginYUm : Integer;
    BBox : TCoordRect;
    CompVal : String;
    IsCopperTrack : Boolean;
Begin
    Mm := 1 / 393700.7874;
    Inputs := TStringList.Create;
    OutLines := TStringList.Create;
    ServerDoc := Nil;
    Try
        Inputs.LoadFromFile('__INPUTS__');
        PcbPath := Inputs.Strings(0);
        ResetParameters;
        ServerDoc := Client.OpenDocument('PCB', PcbPath);
        If ServerDoc = Nil Then
        Begin
            OutLines.Add('Failed=Could not open PCB document: ' + PcbPath);
            OutLines.SaveToFile('__STATUS__');
            Exit;
        End;
        Client.ShowDocument(ServerDoc);
        Board := PCBServer.GetPCBBoardByPath(PcbPath);
        If Board = Nil Then
            Board := PCBServer.GetCurrentPCBBoard;
        If Board = Nil Then
        Begin
            OutLines.Add('Failed=Could not resolve PCB board object: ' + PcbPath);
            OutLines.SaveToFile('__STATUS__');
            Exit;
        End;
        OutLines.Add('META|PCB|' + CleanPcbField(Board.FileName));
        OutLines.Add('META|BBOX_ROTATED|1');
        LayerCount := 0;
        CopperUm := 0;
        InnerCopperUm := 0;
        Try
            Stack := Board.LayerStack_V7;
            If Stack <> Nil Then
            Begin
                LayerObj := Stack.FirstLayer;
                While LayerObj <> Nil Do
                Begin
                    ThickMils := 0;
                    Try
                        ThickMils := LayerObj.CopperThickness / 10000.0;
                    Except
                        ThickMils := 0;
                    End;
                    If ThickMils > 0 Then
                    Begin
                        LayerCount := LayerCount + 1;
                        If (LayerObj.LayerID = eTopLayer) Or (LayerObj.LayerID = eBottomLayer) Then
                        Begin
                            If (LayerObj.LayerID = eTopLayer) Or (CopperUm = 0) Then
                                CopperUm := Round(ThickMils * 25.4);
                        End
                        Else If InnerCopperUm = 0 Then
                            InnerCopperUm := Round(ThickMils * 25.4);
                    End;
                    LayerObj := Stack.NextLayer(LayerObj);
                End;
            End;
        Except
            LayerCount := 0;
        End;
        If LayerCount <= 0 Then LayerCount := 4;
        OriginXUm := Round(Board.BoardOutline.BoundingRectangle.Left * Mm * 1000);
        OriginYUm := Round(Board.BoardOutline.BoundingRectangle.Bottom * Mm * 1000);
        OutLines.Add(
            'BOARD|' +
            FmtNum((Board.BoardOutline.BoundingRectangle.Right - Board.BoardOutline.BoundingRectangle.Left) * Mm) + '|' +
            FmtNum((Board.BoardOutline.BoundingRectangle.Top - Board.BoardOutline.BoundingRectangle.Bottom) * Mm) + '|' +
            IntToStr(LayerCount)
        );
        If CopperUm > 0 Then OutLines.Add('COPPER|' + IntToStr(CopperUm));
        If InnerCopperUm > 0 Then OutLines.Add('INNER_COPPER|' + IntToStr(InnerCopperUm));
        OutLines.Add('ORIGIN|' + IntToStr(OriginXUm) + '|' + IntToStr(OriginYUm));

        Iter := Board.BoardIterator_Create;
        Try
            Iter.AddFilter_ObjectSet(MkSet(eComponentObject));
            Iter.AddFilter_LayerSet(AllLayers);
            Iter.AddFilter_Method(eProcessAll);
            Comp := Iter.FirstPCBObject;
            While Comp <> Nil Do
            Begin
                BBox := Comp.BoundingRectangleNoNameComment;
                CompVal := '';
                Try
                    If Comp.Comment <> Nil Then CompVal := Comp.Comment.Text;
                Except
                    CompVal := '';
                End;
                OutLines.Add(
                    'COMP|' + CleanPcbField(Comp.Name.Text) + '|' + CleanPcbField(Comp.Pattern) + '|' +
                    CleanPcbField(Layer2String(Comp.Layer)) + '|' +
                    FmtNum(((BBox.Left + BBox.Right) * 0.5) * Mm) + '|' +
                    FmtNum(((BBox.Bottom + BBox.Top) * 0.5) * Mm) + '|' +
                    FmtNum(Comp.Rotation) + '|' +
                    FmtNum((BBox.Right - BBox.Left) * Mm) + '|' + FmtNum((BBox.Top - BBox.Bottom) * Mm) + '|' +
                    CleanPcbField(CompVal)
                );
                Comp := Iter.NextPCBObject;
            End;
        Finally
            Board.BoardIterator_Destroy(Iter);
        End;

        Iter := Board.BoardIterator_Create;
        Try
            Iter.AddFilter_ObjectSet(MkSet(eTrackObject));
            Iter.AddFilter_LayerSet(AllLayers);
            Iter.AddFilter_Method(eProcessAll);
            Track := Iter.FirstPCBObject;
            While Track <> Nil Do
            Begin
                LayerName := Layer2String(Track.Layer);
                IsCopperTrack := (Track.Layer = eTopLayer) Or (Track.Layer = eBottomLayer) Or
                    ((Track.Layer >= eMidLayer1) And (Track.Layer <= eMidLayer30)) Or
                    ((Track.Layer >= eInternalPlane1) And (Track.Layer <= eInternalPlane16)) Or
                    (Pos('Mid-Layer', LayerName) > 0) Or (Pos('Internal', LayerName) > 0);
                If (Track.Net <> Nil) And IsCopperTrack Then
                    OutLines.Add(
                        'TRACK|' + CleanPcbField(Track.Net.Name) + '|' + CleanPcbField(LayerName) + '|' +
                        FmtNum(Track.x1 * Mm) + '|' + FmtNum(Track.y1 * Mm) + '|' +
                        FmtNum(Track.x2 * Mm) + '|' + FmtNum(Track.y2 * Mm) + '|' +
                        FmtNum(Track.Width * Mm)
                    );
                Track := Iter.NextPCBObject;
            End;
        Finally
            Board.BoardIterator_Destroy(Iter);
        End;

        Iter := Board.BoardIterator_Create;
        Try
            Iter.AddFilter_ObjectSet(MkSet(eViaObject));
            Iter.AddFilter_LayerSet(AllLayers);
            Iter.AddFilter_Method(eProcessAll);
            Via := Iter.FirstPCBObject;
            While Via <> Nil Do
            Begin
                If Via.Net <> Nil Then NetName := CleanPcbField(Via.Net.Name)
                Else NetName := '';
                OutLines.Add(
                    'VIA|' + NetName + '|' + FmtNum(Via.x * Mm) + '|' + FmtNum(Via.y * Mm) + '|' +
                    FmtNum(Via.HoleSize * Mm) + '|' + FmtNum(Via.Size * Mm)
                );
                Via := Iter.NextPCBObject;
            End;
        Finally
            Board.BoardIterator_Destroy(Iter);
        End;

        Try
            Iter := Board.BoardIterator_Create;
            Try
                Iter.AddFilter_ObjectSet(MkSet(eViolationObject));
                Iter.AddFilter_LayerSet(AllLayers);
                Iter.AddFilter_Method(eProcessAll);
                Viol := Iter.FirstPCBObject;
                While Viol <> Nil Do
                Begin
                    OutLines.Add('DRC|' + CleanPcbField(Viol.Name) + '|Error|' + CleanPcbField(Viol.Description));
                    Viol := Iter.NextPCBObject;
                End;
            Finally
                Board.BoardIterator_Destroy(Iter);
            End;
        Except
        End;

        OutLines.SaveToFile('__DUMP__');
        OutLines.Clear;
        OutLines.Add('Complete');
        OutLines.SaveToFile('__STATUS__');
    Finally
        If ServerDoc <> Nil Then
            Try Client.CloseDocument(ServerDoc); Except End;
        OutLines.Free;
        Inputs.Free;
    End;
End;
